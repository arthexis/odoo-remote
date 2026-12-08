"""Pure tax-exclusive, zero-discount quotation planning and snapshot verification."""
from typing import Optional
from dataclasses import dataclass
import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


class QuoteError(ValueError):
    pass


def ident(v):
    if type(v) is not int or not 0 < v <= 2147483647:
        raise QuoteError('Invalid record ID')
    return v


def decimal(v):
    try:
        if isinstance(v, bool) or not isinstance(v, (str, int, float, Decimal)) or len(str(v)) > 64:
            raise ValueError
        d = Decimal(str(v))
        if not d.is_finite() or d.copy_abs() > 10**9 or not -8 <= d.as_tuple().exponent <= 9:
            raise ValueError
        return d
    except (ValueError, InvalidOperation):
        raise QuoteError('Invalid decimal') from None


def quantum(v):
    d = decimal(v).normalize()
    if d.as_tuple().digits != (1,) or d <= 0 or not -6 <= d.as_tuple().exponent <= 0:
        raise QuoteError('Unsupported precision')
    return d


def label(v, limit, *, empty=False):
    if not isinstance(v, str) or len(v) > limit or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise QuoteError('Invalid label')
    v = v.strip()
    if not v and not empty:
        raise QuoteError('Empty label')
    return v


def taxes(v):
    if not isinstance(v, (list, tuple)) or len(v) > 32:
        raise QuoteError('Invalid tax IDs')
    ids = tuple(ident(x) for x in v)
    if len(set(ids)) != len(ids):
        raise QuoteError('Duplicate tax ID')
    return tuple(sorted(ids))


def rounded(n, q):
    return n.quantize(q, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Line:
    sequence: int
    name: str
    product: Optional[int] = None
    uom: Optional[int] = None
    quantity: Decimal = Decimal(0)
    price: Decimal = Decimal(0)
    tax_ids: tuple = ()


@dataclass(frozen=True)
class Plan:
    lines: tuple
    price_quantum: Decimal
    money: Decimal
    untaxed: Decimal


def plan_lines(rows, *, price_quantum, money='0.01'):
    """Rows supply name, product_id, uom_id, quantity, unit_price, tax_ids and optional section."""
    if not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= 500:
        raise QuoteError('Invalid row count')
    with localcontext() as ctx:
        ctx.prec = 48
        pq, mq = quantum(price_quantum), quantum(money)
        lines, previous, total = [], '', Decimal(0)
        for row in rows:
            if not isinstance(row, dict) or not {'name','product_id','uom_id','quantity','unit_price','tax_ids'} <= row.keys():
                raise QuoteError('Incomplete line')
            if set(row) - {'name','product_id','uom_id','quantity','unit_price','tax_ids','section'}:
                raise QuoteError('Unexpected line field')
            section = label(row.get('section',''), 200, empty=True)
            if section and section != previous:
                lines.append(Line((len(lines)+1)*10, section))
            previous = section
            qty, price = decimal(row['quantity']), decimal(row['unit_price'])
            if qty <= 0 or qty.as_tuple().exponent < -4 or price < 0 or rounded(price,pq) != price:
                raise QuoteError('Invalid quantity or stored price precision')
            line = Line((len(lines)+1)*10,label(row['name'],500),ident(row['product_id']),ident(row['uom_id']),qty,rounded(price,pq),taxes(row['tax_ids']))
            total += rounded(qty*price,mq)
            if total > 10**9:
                raise QuoteError('Monetary total exceeds bound')
            lines.append(line)
        return Plan(tuple(lines),pq,mq,total)


def _wire(d):
    v = float(d)
    if Decimal(str(v)) != d:
        raise QuoteError('Lossy RPC numeric conversion')
    return v


def commands(plan):
    """Return Odoo one2many create commands, without sending them."""
    result = []
    for line in plan.lines:
        values = {'sequence':line.sequence,'name':line.name}
        if line.product is None:
            values['display_type']='line_section'
        else:
            values.update(product_id=line.product,product_uom=line.uom,
                          product_uom_qty=_wire(line.quantity),price_unit=_wire(line.price),
                          discount=0.0,tax_id=[(6,0,list(line.tax_ids))])
        result.append((0,0,values))
    return result


def _snapshot_amount(v, q):
    # Odoo's monetary fields cross an IEEE-754 RPC boundary. Accept only
    # float noise near a currency quantum, not genuine fractional amounts.
    if isinstance(v, float):
        if not math.isfinite(v) or abs(v) > 10**9:
            raise QuoteError('Invalid monetary snapshot')
        raw = Decimal(str(v))
        nearest = rounded(raw, q)
        tolerance = min(q / 100, Decimal(str(4 * math.ulp(v))))
        return nearest if abs(raw-nearest) <= tolerance else raw
    return decimal(v)


def _many(v):
    if not isinstance(v,(list,tuple)) or len(v)!=2 or not isinstance(v[1],str):
        raise QuoteError('Invalid many2one snapshot')
    return ident(v[0])


def verify(plan, order, items, *, order_id, partner_id, pricelist_id, currency_id, expected_line_taxes):
    """Verify complete, sequence-ordered readback. Taxes must be independently supplied by caller.

    A missing/malformed snapshot is unavailable, a complete unequal snapshot is a mismatch.
    This does not determine whether a tax policy is correct, or fetch/retry/write anything.
    """
    def status(kind, reason):
        return {'status':kind,'reason':reason}
    for v in (order_id,partner_id,pricelist_id,currency_id): ident(v)
    ordinary = [l for l in plan.lines if l.product is not None]
    if not isinstance(expected_line_taxes,(list,tuple)) or len(expected_line_taxes)!=len(ordinary):
        raise QuoteError('Expected line taxes required')
    with localcontext() as ctx:
        ctx.prec=48
        et = tuple(decimal(v) for v in expected_line_taxes)
        if any(rounded(v,plan.money)!=v for v in et):
            raise QuoteError('Invalid expected tax precision')
        hdr = {'id','state','partner_id','pricelist_id','currency_id','order_line','amount_untaxed','amount_tax','amount_total'}
        common = {'id','order_id','sequence','name','display_type','product_id','product_uom','product_uom_qty','price_unit','discount','tax_id','price_subtotal','price_tax'}
        if not isinstance(order,dict) or not hdr <= order.keys() or not isinstance(items,(list,tuple)) or len(items)>1001:
            return status('unavailable','incomplete_snapshot')
        if any(not isinstance(x,dict) or not common <= x.keys() for x in items):
            return status('unavailable','incomplete_line')
        try:
            if not isinstance(order['order_line'],(list,tuple)):
                raise QuoteError('Invalid order line IDs')
            ids = tuple(ident(i) for i in order['order_line'])
            item_ids = tuple(ident(x['id']) for x in items)
            actual_header=(ident(order['id']),order['state'],_many(order['partner_id']),_many(order['pricelist_id']),_many(order['currency_id']))
            if not isinstance(order['state'],str): raise QuoteError('Invalid state')
            if actual_header!=(order_id,'draft',partner_id,pricelist_id,currency_id):
                return status('mismatch','header')
            if len(set(ids))!=len(ids) or len(set(item_ids))!=len(item_ids):
                return status('mismatch','duplicate_line_id')
            if set(ids)!=set(item_ids):
                return status('unavailable','incomplete_line_set')
            if len(items)!=len(plan.lines): return status('mismatch','line_count')
            tax_i=0
            for want,got in zip(plan.lines,items):
                if type(got['sequence']) is not int or not isinstance(got['name'],str):
                    raise QuoteError('Invalid line metadata')
                if (_many(got['order_id']),got['sequence'],got['name'])!=(order_id,want.sequence,want.name):
                    return status('mismatch','line_order_or_identity')
                nums=tuple(decimal(got[k]) for k in ('product_uom_qty','price_unit','discount')) + tuple(_snapshot_amount(got[k],plan.money) for k in ('price_subtotal','price_tax'))
                actual_taxes=taxes(got['tax_id'])
                if want.product is None:
                    if got['display_type']!='line_section' or got['product_id'] is not False or got['product_uom'] is not False or actual_taxes or any(nums):
                        return status('mismatch','section')
                else:
                    if got['display_type'] is not False: return status('mismatch','display_type')
                    if (_many(got['product_id']),_many(got['product_uom']),actual_taxes)!=(want.product,want.uom,want.tax_ids):
                        return status('mismatch','product_unit_or_tax')
                    if nums!=(want.quantity,want.price,Decimal(0),rounded(want.quantity*want.price,plan.money),et[tax_i]):
                        return status('mismatch','line_amount')
                    tax_i+=1
            expected_tax=sum(et,Decimal(0))
            totals=tuple(_snapshot_amount(order[k],plan.money) for k in ('amount_untaxed','amount_tax','amount_total'))
            if totals!=(plan.untaxed,expected_tax,plan.untaxed+expected_tax):
                return status('mismatch','header_amount')
            return status('verified','exact_snapshot')
        except (QuoteError,InvalidOperation):
            return status('unavailable','malformed_snapshot')
