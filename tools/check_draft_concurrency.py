"""Real PostgreSQL draft-state race acceptance, disposable CI only."""
from odoo import api, Command, SUPERUSER_ID
from psycopg2.errors import SerializationFailure, LockNotAvailable


def run(env):
    assert env.cr.dbname == 'draft_ci'
    registry = env.registry
    country = env.ref('base.us')
    env.company.partner_id.country_id = country
    env.company.account_fiscal_country_id = country
    partner = env['res.partner'].create({'name':'Synthetic concurrency customer'})
    product = env['product.product'].create({'name':'Synthetic concurrency product',
                                             'detailed_type':'consu','list_price':10})
    pricelist = env['product.pricelist'].create({'name':'Synthetic concurrency prices',
        'currency_id':env.company.currency_id.id})
    order = env['sale.order'].create({'partner_id':partner.id, 'pricelist_id':pricelist.id,
        'order_line':[Command.create({'product_id':product.id,'product_uom_qty':1,
                                      'price_unit':10,'tax_id':[Command.clear()]})]})
    env.flush_all()
    oid, name, pid, lid = order.id, order.name, partner.id, order.order_line.id
    env.cr.commit()
    with registry.cursor() as editing:
        editor = api.Environment(editing, SUPERUSER_ID, {})['sale.order'].browse(oid)
        editor.quotation_draft_edit(name,pid,{'id':lid,'price_unit':12})
        with registry.cursor() as competing:
            try:
                with competing.savepoint():
                    competing.execute('SELECT id FROM sale_order WHERE id=%s FOR UPDATE NOWAIT',(oid,))
            except LockNotAvailable:
                pass
            else:
                raise AssertionError('Edit did not retain order row lock')
        editing.commit()
    with registry.cursor() as stale:
        old = api.Environment(stale, SUPERUSER_ID, {})['sale.order'].browse(oid)
        assert old.state == 'draft'
        with registry.cursor() as confirming:
            current = api.Environment(confirming, SUPERUSER_ID, {})['sale.order'].browse(oid)
            current.action_confirm()
            assert current.state == 'sale'
            confirming.commit()
        try:
            old.quotation_draft_edit(name,pid,{'id':lid,'price_unit':99})
        except SerializationFailure:
            pass
        else:
            raise AssertionError('Stale draft edit was not rejected')
        stale.rollback()
    with registry.cursor() as readback:
        fresh = api.Environment(readback, SUPERUSER_ID, {})['sale.order'].browse(oid)
        assert fresh.state == 'sale' and fresh.order_line.price_unit == 12
    print('ODOO_QUOTATION_DRAFT_CONCURRENCY_OK', flush=True)


if 'env' in globals():
    run(env)
