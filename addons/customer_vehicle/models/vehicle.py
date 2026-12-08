import re
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class CustomerVehicle(models.Model):
    _name = 'customer.vehicle'
    _description = 'Customer Vehicle'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True)
    partner_id = fields.Many2one('res.partner', required=True,
                                 ondelete='restrict', check_company=True, index=True)
    company_id = fields.Many2one('res.company', required=True,
                                 default=lambda self: self.env.company, index=True)
    brand = fields.Char(required=True)
    model = fields.Char(required=True)
    model_year = fields.Integer(required=True)
    vin = fields.Char(required=True, copy=False)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('vin_unique', 'unique(vin)', 'A vehicle with this VIN already exists.'),
    ]

    @api.depends('brand', 'model', 'model_year')
    def _compute_name(self):
        for vehicle in self:
            vehicle.name = ' '.join(filter(None, [
                vehicle.brand, vehicle.model, str(vehicle.model_year or '')]))

    @staticmethod
    def _canonical_vin(value):
        if not isinstance(value, str) or not value.strip().isascii():
            raise ValidationError(_('Invalid VIN.'))
        value = value.strip().upper()
        if not re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', value):
            raise ValidationError(_('VIN must contain 17 letters or digits without I, O or Q.'))
        return value

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if 'vin' in vals:
                vals['vin'] = self._canonical_vin(vals['vin'])
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        vals = dict(vals)
        if 'vin' in vals:
            vals['vin'] = self._canonical_vin(vals['vin'])
        return super().write(vals)

    @api.constrains('vin', 'brand', 'model', 'model_year')
    def _check_vehicle(self):
        for vehicle in self:
            if vehicle.vin != self._canonical_vin(vehicle.vin):
                raise ValidationError(_('VIN must be canonical.'))
            if not (vehicle.brand or '').strip() or not (vehicle.model or '').strip():
                raise ValidationError(_('Brand and model are required.'))
            if not 1886 <= vehicle.model_year <= fields.Date.today().year + 2:
                raise ValidationError(_('Invalid model year.'))
