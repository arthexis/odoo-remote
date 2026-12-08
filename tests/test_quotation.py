import copy
from decimal import Decimal as D, ROUND_HALF_UP
from random import Random
import unittest
from odoo_https.quotation import plan_lines, commands, verify, QuoteError


def row(**kw):
    return dict(dict(name='Fixture',product_id=5,uom_id=7,quantity='1.25',unit_price='2.40',tax_ids=[8,9],section='A'),**kw)


def snapshot(plan):
    items=[]; tax=[]
    for i,(op,unused,cmd) in enumerate(commands(plan)):
        section='display_type' in cmd
        qty=D(str(cmd.get('product_uom_qty',0)))
        price=D(str(cmd.get('price_unit',0)))
        sub=(qty*price).quantize(plan.money,rounding=ROUND_HALF_UP)
        t=(sub*D('.1')).quantize(plan.money,rounding=ROUND_HALF_UP) if not section else D(0)
        if not section: tax.append(t)
        items.append(dict(id=i+100,order_id=[10,'Draft'],sequence=cmd['sequence'],name=cmd['name'],
                          display_type=cmd.get('display_type',False),product_id=False if section else [cmd['product_id'],'Product'],
                          product_uom=False if section else [cmd['product_uom'],'Unit'],product_uom_qty=float(qty),
                          price_unit=float(price),discount=0,tax_id=[] if section else cmd['tax_id'][0][2],
                          price_subtotal=float(sub),price_tax=float(t)))
    h=dict(id=10,state='draft',partner_id=[11,'Partner'],pricelist_id=[12,'Price'],currency_id=[13,'Money'],
           order_line=[x['id'] for x in items],amount_untaxed=float(plan.untaxed),amount_tax=float(sum(tax)),amount_total=float(plan.untaxed+sum(tax)))
    return h,items,tax


def check(plan,h,items,t):
    return verify(plan,h,items,order_id=10,partner_id=11,pricelist_id=12,currency_id=13,expected_line_taxes=t)['status']


class Quotation(unittest.TestCase):
    def test_section_transitions(self):
        p=plan_lines([row(section=s) for s in ('A','A','','A','B','B')],price_quantum='.01')
        c=commands(p)
        self.assertEqual([x[2]['name'] for x in c if 'display_type' in x[2]],['A','A','B'])
        self.assertTrue(all(set(x[2])=={'sequence','name','display_type'} for x in c if 'display_type' in x[2]))
        self.assertEqual([x[2]['sequence'] for x in c],list(range(10,100,10)))
        self.assertEqual(check(p,*snapshot(p)),'verified')
    def test_generated_roundtrip(self):
        rng=Random(981)
        for i in range(180):
            rs=[row(section=rng.choice(['','A','B']),quantity=str(D(rng.randrange(1,500))/100),unit_price=str(D(rng.randrange(10000))/100),product_id=rng.randrange(1,4)) for _ in range(rng.randrange(1,12))]
            p=plan_lines(rs,price_quantum='.01')
            self.assertEqual(p.untaxed,sum((D(r['quantity'])*D(r['unit_price'])).quantize(D('.01'),rounding=ROUND_HALF_UP) for r in rs))
            h,items,t=snapshot(p)
            self.assertEqual(check(p,h,items,t),'verified')
            mutated=copy.deepcopy(items); mutated[-1]['price_unit']=float(D(str(mutated[-1]['price_unit']))+D('.01'))
            self.assertEqual(check(p,h,mutated,t),'mismatch')
    def test_mutations(self):
        p=plan_lines([row(),row(section='B')],price_quantum='.01')
        h,items,t=snapshot(p)
        for key,value in [('sequence',99),('name','wrong'),('tax_id',[8]),('product_id',[99,'Other']),('product_uom',[99,'Other']),('discount',1),('price_subtotal',99),('price_tax',99),('order_id',[99,'Other'])]:
            with self.subTest(key=key):
                x=copy.deepcopy(items); x[1][key]=value
                self.assertEqual(check(p,h,x,t),'mismatch')
        self.assertEqual(check(p,h,list(reversed(items)),t),'mismatch')
        self.assertEqual(check(p,h,items[:-1],t),'unavailable')
        x=copy.deepcopy(items); del x[1]['tax_id']
        self.assertEqual(check(p,h,x,t),'unavailable')
        x=copy.deepcopy(items); x[0]['product_uom_qty']=1
        self.assertEqual(check(p,h,x,t),'mismatch')
        for k,v in [('amount_total',99),('currency_id',[99,'Other']),('state','sale')]:
            self.assertEqual(check(p,dict(h,**{k:v}),items,t),'mismatch')
    def test_invalid(self):
        for change in [dict(product_id=True),dict(uom_id=0),dict(quantity='0'),dict(quantity='1.00001'),dict(unit_price='NaN'),dict(unit_price='1.001'),dict(tax_ids=[1,1]),dict(section='a\n'),dict(discount=1),dict(unit_price='1000000000',quantity='2')]:
            with self.subTest(change=change),self.assertRaises(QuoteError): plan_lines([row(**change)],price_quantum='.01')
        with self.assertRaises(QuoteError): plan_lines([row()]*501,price_quantum='.01')
        with self.assertRaises(QuoteError): plan_lines([row()],price_quantum='.05')
    def test_rpc_float_noise(self):
        p=plan_lines([row(quantity='1.5',unit_price='4',section='')],price_quantum='.01')
        h,items,t=snapshot(p)
        items[0]['price_tax']=6.6-6
        self.assertEqual(check(p,h,items,t),'verified')
        items[0]['price_tax']=.60001
        self.assertEqual(check(p,h,items,t),'mismatch')
    def test_missing_expected_tax(self):
        p=plan_lines([row()],price_quantum='.01');h,items,t=snapshot(p)
        with self.assertRaises(QuoteError): check(p,h,items,[])
    def test_zero_price(self):
        p=plan_lines([row(unit_price=0,tax_ids=[],section='')],price_quantum='.01')
        self.assertEqual(check(p,*snapshot(p)),'verified')
