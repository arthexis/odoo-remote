"""Serialize CRM activity admission against lifecycle archival."""
from odoo import api, models
from odoo.exceptions import ValidationError


def protect_targets(cr, lead_ids):
    """Lock and version CRM lead rows in a deterministic order.

    PostgreSQL REPEATABLE READ needs a row-version change, not just a lock:
    an archive transaction with an older snapshot must not miss a committed
    activity. The no-op UPDATE deliberately creates that write conflict.
    Call in the same transaction as activity creation/reassignment, never
    commit here. Native ORM permissions still govern the activity operation.
    """
    ids = sorted(set(lead_ids))
    if not ids:
        return
    cr.execute(
        'SELECT id, lifecycle_paid_archived FROM crm_lead '
        'WHERE id = ANY(%s) ORDER BY id FOR UPDATE', (ids,),
    )
    rows = cr.fetchall()
    if any(archived for _, archived in rows):
        raise ValidationError('Restore the paid opportunity before scheduling an activity.')
    if rows:
        cr.execute('UPDATE crm_lead SET write_date = write_date WHERE id = ANY(%s)',
                   ([row[0] for row in rows],))


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _lifecycle_protect_targets(self, targets):
        crm_model = self.env['ir.model']._get_id('crm.lead')
        ids = [res_id for model_id, res_id in targets if model_id == crm_model and res_id]
        if ids:
            self.env['crm.lead'].flush_model(['lifecycle_paid_archived', 'write_date'])
            protect_targets(self.env.cr, ids)

    @api.model_create_multi
    def create(self, vals_list):
        # Resolve ORM context defaults as well as explicit target fields.
        defaults = self.default_get(['res_model_id', 'res_id'])
        targets = [(vals.get('res_model_id', defaults.get('res_model_id')),
                    vals.get('res_id', defaults.get('res_id'))) for vals in vals_list]
        self._lifecycle_protect_targets(targets)
        return super().create(vals_list)

    def write(self, vals):
        if 'res_model_id' in vals or 'res_id' in vals:
            # Only admission to the new target can introduce a pending activity.
            self._lifecycle_protect_targets([
                (vals.get('res_model_id', record.res_model_id.id),
                 vals.get('res_id', record.res_id)) for record in self
            ])
        return super().write(vals)
