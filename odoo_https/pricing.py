"""Offline CSV validation and bounded decimal quotation price planning."""
import csv
import io
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, Context, localcontext

MONEY = Decimal('0.01')
EXPECTED_COLUMNS = ('sku', 'name', 'kind', 'uom', 'quantity', 'cost_unit', 'sale_unit')
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_STATES = 2000
MAX_TRANSITIONS = 300000
TICKS = (0, -1, 1, -2, 2, -3, 3, -4, 4)


class CatalogError(ValueError):
    pass


def number(value):
    try:
        text = str(value)
        if len(text) > 64:
            raise ValueError
        n = Decimal(text)
        if not n.is_finite() or n.copy_abs() > 10**9 or not -8 <= n.as_tuple().exponent <= 9:
            raise ValueError
        return n
    except (ValueError, InvalidOperation):
        raise CatalogError('Invalid source number') from None


def read_manifest(path):
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise CatalogError('CSV exceeds byte limit')
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
        columns = tuple(reader.fieldnames or ())
        if columns not in (EXPECTED_COLUMNS, EXPECTED_COLUMNS + ('section',)):
            raise CatalogError('Invalid CSV columns')
        rows, seen = [], set()
        for row in reader:
            if len(rows) >= MAX_ROWS or set(row) != set(columns) or any(v is None for v in row.values()):
                raise CatalogError('Invalid CSV row or row count')
            for field, bound in (('sku', 64), ('name', 500), ('uom', 100), ('kind', 7), ('section', 200)):
                if field not in row:
                    continue
                raw = row[field]
                row[field] = raw.strip()
                if (any(ord(c) < 32 or ord(c) == 127 for c in raw) or len(row[field]) > bound
                        or (field != 'section' and not row[field])):
                    raise CatalogError('Invalid product identity')
            if row['sku'] in seen or row['kind'] not in ('goods', 'service'):
                raise CatalogError('Duplicate SKU or invalid product kind')
            seen.add(row['sku'])
            q, c, p = (number(row[k]) for k in ('quantity', 'cost_unit', 'sale_unit'))
            if q <= 0 or q.as_tuple().exponent < -4 or c < 0 or p < 0:
                raise CatalogError('Invalid quantity or price')
            rows.append(row)
        if not rows:
            raise CatalogError('Expected at least one item')
        return rows
    except (UnicodeError, csv.Error):
        raise CatalogError('Invalid CSV encoding or syntax') from None


def _quantum(value):
    n = number(value).normalize()
    if n <= 0 or n.as_tuple().digits != (1,) or not -6 <= n.as_tuple().exponent <= 0:
        raise CatalogError('Unsupported decimal precision')
    return n


def reconcile_prices(lines, expected, quantum, money=MONEY):
    """Return nonnegative prices within four ticks of rounded source prices.

    Exact integer state arithmetic uses 10^-10 raw units, since quantity has
    at most four decimal places and unit price at most six. The compact path
    is a base-nine integer (at most 1585 bits for 500 rows). The frontier and
    transitions are bounded; a pruned search may reject a feasible solution.
    """
    if not isinstance(lines, (list, tuple)) or not 1 <= len(lines) <= MAX_ROWS:
        raise CatalogError('Invalid item count')
    with localcontext(Context(prec=48, rounding=ROUND_HALF_UP)) as ctx:
        ctx.prec = 48
        ctx.rounding = ROUND_HALF_UP
        quantum, money = _quantum(quantum), _quantum(money)
        wanted = number(expected)
        if wanted < 0:
            raise CatalogError('Invalid quantity or price')
        try:
            qty = [number(row['quantity']) for row in lines]
            source = [number(row['sale_unit']) for row in lines]
        except (TypeError, KeyError):
            raise CatalogError('Invalid price row') from None
        if any(q <= 0 or q.as_tuple().exponent < -4 for q in qty) or any(p < 0 for p in source):
            raise CatalogError('Invalid quantity or price')
        target = int(wanted.quantize(money) / money)
        bases = [int(p.quantize(quantum) / quantum) for p in source]
        # Raw integer extension = price tick * quantity * 10^10.
        units = [int(q * quantum * 10**10) for q in qty]
        coin = int(money * 10**10)
        def rnd(raw):
            return (2*raw + coin)//(2*coin)
        raw = sum(p*q for p,q in zip(bases,units))
        line_total = sum(rnd(p*q) for p,q in zip(bases,units))
        if rnd(raw) == line_total == target:
            return [Decimal(p)*quantum for p in bases]
        # Suffix bounds are admissible: exclude states that cannot possibly
        # hit the final rounding interval or line total, without heuristic loss.
        options = []
        for base, unit in zip(bases, units):
            options.append([(k,t,t*unit,rnd((base+t)*unit)-rnd(base*unit))
                            for k,t in enumerate(TICKS) if base+t >= 0])
        suffix = [(0,0,0,0)]*(len(options)+1)
        for i in range(len(options)-1,-1,-1):
            a,b,c,d = suffix[i+1]
            suffix[i] = (a+min(o[2] for o in options[i]), b+max(o[2] for o in options[i]),
                         c+min(o[3] for o in options[i]), d+max(o[3] for o in options[i]))
        low = target*coin - coin//2 - raw
        high = target*coin + coin//2 - 1 - raw
        need = target-line_total
        states = {(0,0):(0,0,0)}
        transitions = 0
        for i, choices in enumerate(options):
            nxt = {}
            a,b,c,d = suffix[i+1]
            for k,t,dr,dd in choices:
                for (r,l),(changed,magnitude,path) in states.items():
                    transitions += 1
                    if transitions > MAX_TRANSITIONS:
                        raise CatalogError('Price search budget exhausted')
                    nr,nl = r+dr,l+dd
                    if nr+b < low or nr+a > high or nl+d < need or nl+c > need:
                        continue
                    key = nr,nl
                    score = changed+bool(t),magnitude+abs(t)
                    prev = nxt.get(key)
                    if prev is None or score < prev[:2]:
                        nxt[key] = (*score,path*9+k)
            if not nxt:
                raise CatalogError('No exact stored-price reconciliation within search bounds')
            if len(nxt)>MAX_STATES:
                nxt=dict(sorted(nxt.items(),key=lambda x:(abs(raw+x[0][0]-target*coin)+abs(line_total+x[0][1]-target)*coin,x[1][:2],x[0]))[:MAX_STATES])
            states=nxt
        valid=[v for (r,l),v in states.items() if rnd(raw+r)==target and line_total+l==target]
        if not valid:
            raise CatalogError('No exact stored-price reconciliation within search bounds')
        path=min(valid,key=lambda v:v[:2])[2]
        for i in range(len(bases)-1,-1,-1):
            path,k=divmod(path,9)
            bases[i]+=TICKS[k]
        if rnd(sum(p*q for p,q in zip(bases,units))) != target or sum(rnd(p*q) for p,q in zip(bases,units)) != target:
            raise CatalogError('Price planning failed')
        return [Decimal(p)*quantum for p in bases]
