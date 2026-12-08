from datetime import timedelta
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestActivityGuard(TransactionCase):
    def test_admission_and_reassignment(self):
        lead_model = self.env['crm.lead']
        stage = self.env['crm.stage'].create({'name': 'Synthetic paid', 'is_won': True, 'fold': True})
        self.env['ir.config_parameter'].sudo().set_param('crm_lifecycle.paid_stage_id', stage.id)
        paid = lead_model.create({'name': 'Synthetic paid lead', 'type': 'opportunity', 'stage_id': stage.id, 'probability': 100})
        other = lead_model.create({'name': 'Synthetic other lead'})
        paid.flush_recordset()
        self.env.cr.execute('UPDATE crm_lead SET date_last_stage_update = %s WHERE id = %s',
                            (fields.Datetime.now() - timedelta(days=40), paid.id))
        paid.invalidate_recordset(['date_last_stage_update'])
        self.assertEqual(lead_model._cron_lifecycle_archive_paid(), 1)
        self.assertTrue(paid.lifecycle_paid_archived)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            paid.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.user.id)
        activity = other.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.user.id)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            activity.write({'res_id': paid.id})
        paid.action_unarchive()
        activity.write({'res_id': paid.id})
        self.assertEqual(activity.res_id, paid.id)
        self.assertFalse(paid.lifecycle_paid_archived)
