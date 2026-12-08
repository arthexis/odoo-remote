from odoo_https.catalog import CatalogReader, CatalogError, CATALOG_METHODS
import unittest

class Fake:
    allowlist = frozenset(CATALOG_METHODS)
    def __init__(self):
        self.calls=[]
        self.products=[]
    def call(self,u,p,model,method,args,opts):
        self.calls.append((model,method,args,opts))
        assert (model,method) in self.allowlist
        if method=='fields_get': return {'detailed_type':{'selection':[['consu','Goods'],['service','Service']]}}
        if model=='product.template': return self.products[:opts['limit']]
        rows=[dict(id=i,name=str(i),category_id=[1,'Unit'],uom_type='reference') for i in range(1,5)]
        return [r for r in rows if r['id']>args[0][0][2]][:opts['limit']]

class Tests(unittest.TestCase):
    def setUp(self):
        self.fake=Fake(); self.reader=CatalogReader(self.fake,lambda m:('fixture','synthetic'),page_size=2,max_rows=4)
    def test_pages(self):
        field,choices,cats,units=self.reader.inspect()
        self.assertEqual(field,'detailed_type'); self.assertEqual([r['id'] for r in cats],[1,2,3,4]); self.assertEqual(len(units),4)
    def test_cap(self):
        with self.assertRaisesRegex(CatalogError,'bound'): CatalogReader(self.fake,lambda m:('x','y'),max_rows=3).inspect()
    def test_sku(self):
        self.assertIsNone(self.reader.find_sku('SKU'))
        row=dict(id=1,name='Fixture',default_code='SKU',uom_id=[1,'Unit'],detailed_type='consu',product_variant_id=[1,'Fixture'])
        self.fake.products=[row]; self.assertEqual(self.reader.find_sku('SKU'),row)
        self.fake.products.append(dict(row,id=2))
        with self.assertRaisesRegex(CatalogError,'Duplicate'): self.reader.find_sku('SKU')
    def test_denied_before_credentials(self):
        self.fake.allowlist=frozenset()
        with self.assertRaisesRegex(CatalogError,'not allowed'): self.reader.inspect()
        self.assertFalse(self.fake.calls)
    def test_bad_sku(self):
        with self.assertRaises(CatalogError): self.reader.find_sku('bad\n')
        self.assertFalse(self.fake.calls)
