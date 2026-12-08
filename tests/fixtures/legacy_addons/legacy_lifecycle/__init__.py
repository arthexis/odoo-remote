from odoo import fields, models


class LegacyLead(models.Model):
    _inherit = 'crm.lead'

    old_marker = fields.Boolean(readonly=True, copy=False, index=True)

    def _old_cron(self):
        return 0
