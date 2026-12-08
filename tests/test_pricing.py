import tempfile
from pathlib import Path
from decimal import Decimal as D
import unittest
from odoo_https.pricing import read_manifest, reconcile_prices, CatalogError, EXPECTED_COLUMNS

class Pricing(unittest.TestCase):
    def csv(self, *rows):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'input.csv'
            p.write_text(','.join(EXPECTED_COLUMNS)+'\n'+'\n'.join(rows)+'\n')
            return read_manifest(p)
    def test_valid(self):
        self.assertEqual(self.csv(' A ,Sample,goods,unit,1,2,3')[0]['sku'],'A')
    def test_invalid(self):
        for row in ('A,X,goods,unit,1,2,3,extra','A,X,goods,unit,1,2','A,X,goods,unit,1,2,NaN','A,X,goods,unit,1,2,1e999','A,X,goods,unit,0,2,3'):
            with self.subTest(row=row),self.assertRaises(CatalogError): self.csv(row)
        with self.assertRaises(CatalogError): self.csv('A,X,goods,u,1,2,3',' A ,Y,service,h,1,2,3')
    def test_legacy_reconciliation(self):
        rows=[dict(quantity='4' if i==5 else '20' if i==6 else '1',sale_unit='100.001') for i in range(35)]
        target=sum(D(r['quantity'])*100 for r in rows)-D('.24')
        plan=reconcile_prices(rows,target,D('.01'))
        self.assertEqual(plan[5:7],[D('99.99')]*2)
        self.assertEqual(sum(p*D(r['quantity']) for p,r in zip(plan,rows)),target)
    def test_fractional_raw_total(self):
        rows=[dict(quantity='1.25',sale_unit='1.00')]
        self.assertEqual(reconcile_prices(rows,'1.26',D('.01')),[D('1.01')])
    def test_impossible(self):
        with self.assertRaises(CatalogError): reconcile_prices([dict(quantity='20',sale_unit='100.009')],'1999.99',D('.01'))
    def test_quantum(self):
        with self.assertRaises(CatalogError): reconcile_prices([dict(quantity='1',sale_unit='1')],'1',D('.05'))
