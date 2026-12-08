"""Linux resource-budget acceptance with fresh isolated Python processes."""
import json
from pathlib import Path
import subprocess
import sys
import resource
from decimal import Decimal as D, ROUND_HALF_UP
from random import Random
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from odoo_https.pricing import reconcile_prices, CatalogError

CASES = ('legacy35', 'fast500', 'stress50', 'stress500')


def child(case):
    resource.setrlimit(resource.RLIMIT_AS, (128*1024**2, 128*1024**2))
    rng = Random(981)
    n = 35 if case == 'legacy35' else 50 if case == 'stress50' else 500
    quantities = ([('4' if i==5 else '20' if i==6 else '1') for i in range(n)] if case == 'legacy35'
                  else ['1']*n if case == 'fast500'
                  else [str(D(rng.randint(1,1000000))/10000) for _ in range(n)])
    rows = [dict(quantity=q, sale_unit='100.001') for q in quantities]
    target = sum(D(q)*100 for q in quantities).quantize(D('.01'),rounding=ROUND_HALF_UP)
    target -= D('.24') if case == 'legacy35' else D(0) if case == 'fast500' else D('.13')
    start = perf_counter()
    try:
        plan = reconcile_prices(rows, target, '.01')
        ext = [p*D(q) for p,q in zip(plan,quantities)]
        rnd = lambda x:x.quantize(D('.01'),rounding=ROUND_HALF_UP)
        assert rnd(sum(ext)) == sum(map(rnd,ext)) == target
        status = 'accepted'
    except CatalogError as exc:
        if not case.startswith('stress') or str(exc) != 'Price search budget exhausted':
            raise
        status = 'budget_exhausted'
    assert case.startswith('stress') or status == 'accepted'
    print(json.dumps(dict(case=case, status=status, elapsed_s=round(perf_counter()-start,4),
                          peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))


if __name__ == '__main__':
    if len(sys.argv)>1:
        assert sys.argv[1] in CASES
        child(sys.argv[1])
    else:
        for case in CASES:
            out=subprocess.run([sys.executable,'-S',str(Path(__file__).resolve()),case],
                               capture_output=True,text=True,check=True,timeout=7)
            print(out.stdout.strip(),flush=True)
        print('PRICING_RESOURCE_BUDGET_OK')
