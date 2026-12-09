"""Draft-only line editing through the ordinary sale order ORM."""
import math

from odoo import Command, _, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def quotation_draft_edit(self, expected_name, expected_partner_id, change):
        """Edit one existing product line or add one, with normal caller rights."""
        self.ensure_one()
        if (not isinstance(expected_name, str) or not expected_name
                or type(expected_partner_id) is not int or expected_partner_id <= 0
                or not isinstance(change, dict)):
            raise ValidationError(_('Invalid quotation identity or change.'))
        creating = 'product_id' in change
        identity = 'product_id' if creating else 'id'
        if (set(change) - {identity, 'quantity', 'price_unit', 'name'}
                or type(change.get(identity)) is not int or change[identity] <= 0
                or (creating and 'quantity' not in change) or len(change) < 2):
            raise ValidationError(_('Invalid line change.'))
        values = {}
        for key, field in [('quantity', 'product_uom_qty'), ('price_unit', 'price_unit')]:
            if key in change:
                value = change[key]
                if (type(value) not in (int, float) or not 0 <= value <= 10000000
                        or not math.isfinite(value) or (key == 'quantity' and not value)):
                    raise ValidationError(_('Invalid quantity or price.'))
                values[field] = value
        if 'name' in change:
            name = change['name']
            if not isinstance(name, str) or not name.strip() or len(name) > 2000:
                raise ValidationError(_('Invalid description.'))
            values['name'] = name
        return self._quotation_draft_apply(expected_name, expected_partner_id, change, values)

    def _quotation_draft_identity(self, name, partner_id):
        if self.state != 'draft' or self.name != name or self.partner_id.id != partner_id:
            raise ValidationError(_('Quotation identity or state mismatch.'))

    def _quotation_draft_apply(self, expected_name, expected_partner_id, change, values):
        creating = 'product_id' in change
        with self.env.cr.savepoint():
            self.check_access_rights('read')
            self.check_access_rights('write')
            self.check_access_rule('read')
            self.check_access_rule('write')
            # Native row lock serializes with changes to the order, including confirmation.
            self.env.cr.execute('SELECT id FROM sale_order WHERE id = %s FOR UPDATE',
                                (self.id,))
            if not self.env.cr.fetchone():
                raise ValidationError(_('Quotation unavailable.'))
            self.invalidate_recordset()
            self._quotation_draft_identity(expected_name, expected_partner_id)
            before = self.order_line
            if creating:
                product = self.env['product.product'].browse(change['product_id'])
                product.check_access_rights('read')
                product.check_access_rule('read')
                if not product.exists() or not product.active or not product.sale_ok:
                    raise ValidationError(_('Product unavailable for sale.'))
                if product.company_id and product.company_id != self.company_id:
                    raise ValidationError(_('Product company mismatch.'))
                values['product_id'] = product.id
                command = Command.create(values)
            else:
                line = before.filtered(lambda row: row.id == change['id'])
                if not line:
                    raise ValidationError(_('Not an editable product line of this quotation.'))
                line.check_access_rights('read')
                line.check_access_rule('read')
                if line.display_type or line.is_downpayment:
                    raise ValidationError(_('Not an editable product line of this quotation.'))
                command = Command.update(line.id, values)
            self.write({'order_line': [command]})
            self.env.flush_all()
            self.invalidate_recordset()
            self._quotation_draft_identity(expected_name, expected_partner_id)
            after = self.order_line
            if creating:
                line = after - before
                if len(line) != 1 or before - after or line.product_id != product:
                    raise ValidationError(_('Line creation verification failed.'))
            elif set(after.ids) != set(before.ids) or line not in after:
                raise ValidationError(_('Line update verification failed.'))
            line.invalidate_recordset()
            self._quotation_draft_verify(line, values)
            return {'id': self.id, 'line_id': line.id, 'state': self.state,
                    'amount_total': self.amount_total, 'currency_id': self.currency_id.id,
                    'quantity': line.product_uom_qty, 'price_unit': line.price_unit,
                    'name': line.name}

    def _quotation_draft_verify(self, line, values):
        if (line.order_id != self or line.display_type or line.is_downpayment
                or ('name' in values and line.name != values['name'])):
            raise ValidationError(_('Line verification failed.'))
        if 'product_uom_qty' in values and (line.product_uom_qty <= 0 or float_compare(
                line.product_uom_qty, values['product_uom_qty'],
                precision_digits=self.env['decimal.precision'].precision_get('Product Unit of Measure'))):
            raise ValidationError(_('Quantity verification failed.'))
        digits = self.env['decimal.precision'].precision_get('Product Price')
        if 'price_unit' in values and float_compare(
                line.price_unit, values['price_unit'], precision_digits=digits):
            raise ValidationError(_('Price verification failed.'))
