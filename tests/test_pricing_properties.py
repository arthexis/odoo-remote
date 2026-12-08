"""Independent exhaustive oracle for small price-planning problems."""
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
from itertools import product
from random import Random
import unittest
from unittest.mock import patch
from odoo_https import pricing as p


def oracle(rows,target,quantum,money):
    rnd=lambda n:n.quantize(money,rounding=ROUND_HALF_UP)
    bases=[D(r['sale_unit']).quantize(quantum,rounding=ROUND_HALF_UP) for r in rows]
    qty=[D(r['quantity']) for r in rows]
    feasible=[]
    for edits in product(range(-4,5),repeat=len(rows)):
        values=[b+quantum*t for b,t in zip(bases,edits)]
        if min(values)<0: continue
        ext=[v*q for v,q in zip(values,qty)]
        if rnd(sum(ext))==sum(map(rnd,ext))==target:
            feasible.append((sum(t!=0 for t in edits),sum(map(abs,edits))))
    return min(feasible,default=None),bases


class Properties(unittest.TestCase):
    def test_exhaustive_randomized(self):
        rng=Random(981)
        for case in range(180):
            quantum,money=rng.choice([(D('.01'),D('.01')),(D('.001'),D('.01')),(D('.1'),D('1')),(D('.000001'),D('.0001'))])
            rows=[dict(quantity=rng.choice(['0.0001','0.25','1','1.25','3.7','20']),sale_unit=str(quantum*rng.randrange(0,30))) for _ in range(rng.randint(1,3))]
            rnd=lambda x:x.quantize(money,rounding=ROUND_HALF_UP)
            base_total=rnd(sum(D(r['quantity'])*D(r['sale_unit']) for r in rows))
            target=max(D(0),base_total+money*rng.randint(-6,6))
            opt,bases=oracle(rows,target,quantum,money)
            with self.subTest(case=case):
                if opt is None:
                    with self.assertRaises(p.CatalogError): p.reconcile_prices(rows,target,quantum,money)
                else:
                    plan=p.reconcile_prices(rows,target,quantum,money)
                    edits=[int((v-b)/quantum) for v,b in zip(plan,bases)]
                    self.assertEqual((sum(t!=0 for t in edits),sum(map(abs,edits))),opt)
                    self.assertTrue(all(abs(t)<=4 for t in edits))
                    self.assertEqual(plan,p.reconcile_prices(rows,target,quantum,money))
                    self.assertEqual(rnd(sum(v*D(r['quantity']) for v,r in zip(plan,rows))),target)
                    self.assertEqual(sum(rnd(v*D(r['quantity'])) for v,r in zip(plan,rows)),target)
    def test_context_isolation(self):
        with localcontext() as ctx:
            ctx.prec=6
            self.assertEqual(p.reconcile_prices([dict(quantity='1',sale_unit='123456.785')],'123456.79','.01'),[D('123456.79')])
            self.assertEqual(ctx.prec,6)
    def test_budget(self):
        rows=[dict(quantity='1',sale_unit='1')]*10
        with patch.object(p,'MAX_TRANSITIONS',1), self.assertRaisesRegex(p.CatalogError,'budget'):
            p.reconcile_prices(rows,'10.01','.01')
    def test_invalid(self):
        for rows,target in [([{}],'1'),([None],'1'),([dict(quantity='1',sale_unit='1')],'-0.001')]:
            with self.assertRaises(p.CatalogError): p.reconcile_prices(rows,target,'.01')
    def test_max_rows(self):
        rows=[dict(quantity='1',sale_unit='1')]*500
        self.assertEqual(len(p.reconcile_prices(rows,'500','.01')),500)
        with self.assertRaises(p.CatalogError): p.reconcile_prices(rows+[rows[0]],'501','.01')
    def test_legacy_35_rows(self):
        rows=[dict(quantity='4' if i==5 else '20' if i==6 else '1',sale_unit='100.001') for i in range(35)]
        target=sum(D(r['quantity'])*100 for r in rows)-D('.24')
        plan=p.reconcile_prices(rows,target,D('.01'))
        self.assertEqual(plan[5:7],[D('99.99')]*2)
