from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class DraftQuotationTest(TransactionCase):
    def setUp(self):
        super().setUp()
        country = self.env.ref('base.us')
        self.env.company.partner_id.country_id = country
        self.env.company.account_fiscal_country_id = country
        self.partner = self.env['res.partner'].create({'name': 'Synthetic customer'})
        self.product = self.env['product.product'].create({
            'name': 'Synthetic product', 'detailed_type': 'consu', 'list_price': 10})
        self.tax = self.env['account.tax'].create({
            'name': 'Synthetic tax', 'amount': 10, 'amount_type': 'percent',
            'type_tax_use': 'sale', 'country_id': country.id})
        self.product.taxes_id = [Command.set(self.tax.ids)]
        self.pricelist = self.env['product.pricelist'].create({
            'name': 'Synthetic prices', 'currency_id': self.env.company.currency_id.id})
        self.order = self.new_order()
        self.line = self.order.order_line

    def new_order(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id, 'pricelist_id': self.pricelist.id,
            'order_line': [Command.create({'product_id': self.product.id,
                'product_uom_qty': 1, 'price_unit': 10})]})

    def edit(self, change, order=None):
        order = self.order if order is None else order
        return order.quotation_draft_edit(order.name, self.partner.id, change)

    def test_update_native_totals(self):
        result = self.edit({'id': self.line.id, 'quantity': 2,
                            'price_unit': 15, 'name': 'Updated description'})
        self.assertEqual(result['line_id'], self.line.id)
        self.assertEqual(self.line.product_uom_qty, 2)
        self.assertEqual(self.line.price_unit, 15)
        self.assertEqual(self.line.name, 'Updated description')
        self.assertEqual(self.order.state, 'draft')
        self.assertAlmostEqual(self.order.amount_total, 33)
        self.assertEqual(result['amount_total'], self.order.amount_total)

    def test_create_native_defaults_and_repeat_product(self):
        result = self.edit({'product_id': self.product.id, 'quantity': 2})
        added = self.env['sale.order.line'].browse(result['line_id'])
        self.assertNotEqual(added, self.line)
        self.assertEqual(added.product_id, self.product)
        self.assertEqual(added.product_uom, self.product.uom_id)
        self.assertEqual(added.tax_id, self.tax)
        self.assertEqual(added.price_unit, 10)
        self.assertEqual(len(self.order.order_line), 2)
        self.assertAlmostEqual(self.order.amount_total, 33)

    def test_identity_and_state(self):
        change = {'id': self.line.id, 'quantity': 2}
        for name, partner in [('wrong', self.partner.id), (self.order.name, self.partner.id+1)]:
            with self.assertRaises(ValidationError):
                self.order.quotation_draft_edit(name, partner, change)
        self.order.write({'state': 'sent'})
        with self.assertRaises(ValidationError):
            self.edit(change)
        self.order.write({'state': 'sale'})
        with self.assertRaises(ValidationError):
            self.edit(change)
        self.assertEqual(self.line.product_uom_qty, 1)

    def test_foreign_and_section_lines(self):
        foreign = self.new_order().order_line
        with self.assertRaises(ValidationError):
            self.edit({'id': foreign.id, 'price_unit': 20})
        self.order.write({'order_line': [Command.create({
            'display_type': 'line_section', 'name': 'Section'})]})
        section = self.order.order_line.filtered('display_type')
        with self.assertRaises(ValidationError):
            self.edit({'id': section.id, 'name': 'Changed section'})

    def test_invalid_changes(self):
        for change in ({}, {'id': self.line.id}, {'id': self.line.id,'quantity':True},
                       {'id':self.line.id,'price_unit':float('nan')},
                       {'id':self.line.id,'quantity':0},
                       {'id':self.line.id,'state':'sale'},
                       {'product_id':self.product.id,'tax_id':self.tax.id,'quantity':1}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                self.edit(change)
        self.assertEqual(self.line.product_uom_qty, 1)

    def test_native_acl_and_record_rules(self):
        def user(login, group):
            return self.env['res.users'].create({
                'name':login, 'login':login, 'company_id':self.env.company.id,
                'company_ids':[Command.set(self.env.company.ids)],
                'groups_id':[Command.set([self.env.ref(group).id])]})
        limited = user('draft-limited', 'base.group_user')
        salesperson = user('draft-salesperson', 'sales_team.group_sale_salesman')
        other = user('draft-other-salesperson', 'sales_team.group_sale_salesman')
        self.order.user_id = salesperson
        change = {'id':self.line.id,'price_unit':12}
        for denied in (limited, other):
            with self.assertRaises(AccessError):
                self.order.with_user(denied).quotation_draft_edit(
                    self.order.name,self.partner.id,change)
        result = self.order.with_user(salesperson).quotation_draft_edit(
            self.order.name,self.partner.id,change)
        self.assertEqual(result['price_unit'],12)

    def test_verification_rollback(self):
        with patch.object(type(self.order), '_quotation_draft_verify',
                          side_effect=ValidationError('Synthetic verification failure')):
            with self.assertRaises(ValidationError):
                self.edit({'id':self.line.id,'price_unit':25})
            with self.assertRaises(ValidationError):
                self.edit({'product_id':self.product.id,'quantity':3})
        self.assertEqual(self.order.order_line,self.line)
        self.assertEqual(self.line.price_unit,10)
        self.assertAlmostEqual(self.order.amount_total,11)

    def test_inactive_product(self):
        self.product.active = False
        with self.assertRaises(ValidationError):
            self.edit({'product_id':self.product.id,'quantity':1})
