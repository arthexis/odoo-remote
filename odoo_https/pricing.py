"""Offline CSV validation and bounded decimal quotation price planning."""
import csv
import io
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

MONEY = Decimal('0.01')
EXPECTED_COLUMNS = ('sku', 'name', 'kind', 'uom', 'quantity', 'cost_unit', 'sale_unit')
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_STATES = 12000
MAX_TRANSITIONS = 2000000


class CatalogError(ValueError):
    pass


def number(value):
    try:
        text = str(value)
        if len(text) > 64:
            raise ValueError
        n = Decimal(text)
        if not n.is_finite() or abs(n) > 10**9 or not -8 <= n.as_tuple().exponent <= 9:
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
    """Return nonnegative unit prices within four ticks of rounded source prices.

    Both aggregate and per-line HALF_UP totals must match. Search is bounded;
    exhaustion is not proof of mathematical impossibility outside that budget.
    """
    if not isinstance(lines, (list, tuple)) or not 1 <= len(lines) <= MAX_ROWS:
        raise CatalogError('Invalid item count')
    with localcontext() as ctx:
        ctx.prec = 48
        quantum, money = _quantum(quantum), _quantum(money)
        target = number(expected).quantize(money, rounding=ROUND_HALF_UP)
        qty = [number(row['quantity']) for row in lines]
        source = [number(row['sale_unit']) for row in lines]
        if target < 0 or any(q <= 0 or q.as_tuple().exponent < -4 for q in qty) or any(p < 0 for p in source):
            raise CatalogError('Invalid quantity or price')
        prices = [p.quantize(quantum, rounding=ROUND_HALF_UP) for p in source]
        rnd = lambda n: n.quantize(money, rounding=ROUND_HALF_UP)
        raw = sum(p*q for p, q in zip(prices, qty))
        line_total = sum(rnd(p*q) for p, q in zip(prices, qty))
        if rnd(raw) == line_total == target:
            return prices
        states = {(Decimal(0), Decimal(0)): (0, 0, ())}
        transitions = 0
        for i, (base, q) in enumerate(zip(prices, qty)):
            nxt = {}
            for tick in (0, -1, 1, -2, 2, -3, 3, -4, 4):
                new = base + quantum*tick
                if new < 0:
                    continue
                delta = (new-base)*q
                rounded = rnd(new*q)-rnd(base*q)
                for (r, d), (changed, magnitude, edits) in states.items():
                    transitions += 1
                    if transitions > MAX_TRANSITIONS:
                        raise CatalogError('Price search budget exhausted')
                    key = r+delta, d+rounded
                    score = changed+bool(tick), magnitude+abs(tick)
                    if key not in nxt or score < nxt[key][:2]:
                        nxt[key] = (*score, edits+((i,tick),) if tick else edits)
            if len(nxt) > MAX_STATES:
                # Keep nearest candidates deterministically; never accept an approximate result.
                nxt = dict(sorted(nxt.items(), key=lambda x: (
                    abs(raw+x[0][0]-target)+abs(line_total+x[0][1]-target),
                    x[1][:2], x[0]))[:MAX_STATES])
            states = nxt
        valid = [v for (r,d),v in states.items() if rnd(raw+r)==target and line_total+d==target]
        if not valid:
            raise CatalogError('No exact stored-price reconciliation within search bounds')
        for i,tick in min(valid, key=lambda v:v[:2])[2]:
            prices[i] += quantum*tick
        if rnd(sum(p*q for p,q in zip(prices,qty))) != target or sum(rnd(p*q) for p,q in zip(prices,qty)) != target:
            raise CatalogError('Price planning failed')
        return prices
