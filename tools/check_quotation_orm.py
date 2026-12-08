"""Synthetic ORM acceptance; executed by Odoo shell in hosted CI only."""
from decimal import Decimal as D
from odoo_https.quotation import plan_lines, commands, verify


def run(env):
    assert env.cr.dbname == 'transport_ci'
    # The empty CI database has no localization or company fiscal country.
    # Configure only this synthetic transaction, without installing a chart.
    country = env.ref('base.us')
    env.company.partner_id.country_id = country
    env.company.account_fiscal_country_id = country
    env.company.tax_calculation_rounding_method = 'round_per_line'
    partner = env['res.partner'].create({'name':'Synthetic quote partner'})
    product = env['product.product'].create({'name':'Synthetic quote product','detailed_type':'consu'})
    pricelist = env['product.pricelist'].create({'name':'Synthetic quote prices','currency_id':env.company.currency_id.id})
    tax = env['account.tax'].create({'name':'Synthetic ten percent','amount':10,'amount_type':'percent','type_tax_use':'sale','price_include':False,'country_id':country.id})
    money = D(str(env.company.currency_id.rounding))
    scale = env['decimal.precision'].precision_get('Product Price')
    rows=[dict(name='Synthetic first line',product_id=product.id,uom_id=product.uom_id.id,quantity='2',unit_price='10.00',tax_ids=[tax.id],section='First'),
          dict(name='Synthetic second line',product_id=product.id,uom_id=product.uom_id.id,quantity='1.5',unit_price='4.00',tax_ids=[tax.id],section='Second'),
          dict(name='Synthetic repeat line',product_id=product.id,uom_id=product.uom_id.id,quantity='1',unit_price='3.00',tax_ids=[],section='Second')]
    plan=plan_lines(rows,price_quantum=D(1).scaleb(-scale),money=money)
    order=env['sale.order'].create({'partner_id':partner.id,'pricelist_id':pricelist.id,'order_line':commands(plan)})
    env.flush_all()
    header_fields=['id','state','partner_id','pricelist_id','currency_id','order_line','amount_untaxed','amount_tax','amount_total']
    line_fields=['id','order_id','sequence','name','display_type','product_id','product_uom','product_uom_qty','price_unit','discount','tax_id','price_subtotal','price_tax']
    def read():
        return order.read(header_fields)[0],order.order_line.sorted(key=lambda l:(l.sequence,l.id)).read(line_fields)
    def verify_read(h,lines):
        return verify(plan,h,lines,order_id=order.id,partner_id=partner.id,pricelist_id=pricelist.id,currency_id=env.company.currency_id.id,expected_line_taxes=[D('2.00'),D('.60'),D('0')])
    h,lines=read()
    result=verify_read(h,lines)
    assert result['status']=='verified', result
    assert verify_read(h,lines[:-1])['status']=='unavailable'
    order.order_line.filtered(lambda l:not l.display_type)[0].price_unit=11
    env.flush_all()
    assert verify_read(*read())['status']=='mismatch'
    order_id = order.id
    env.cr.rollback()
    env.invalidate_all(flush=False)
    assert not env['sale.order'].browse(order_id).exists()
    print('ODOO_QUOTATION_PLAN_VERIFY_OK',flush=True)


if 'env' in globals():
    run(env)
