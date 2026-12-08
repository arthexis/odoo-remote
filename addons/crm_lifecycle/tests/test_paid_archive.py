from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPaidArchive(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Lead = cls.env["crm.lead"].with_context(active_test=False)
        cls.paid = cls.env["crm.stage"].create({
            "name": "Paid test", "is_won": True, "fold": True, "sequence": 73,
        })
        cls.other = cls.env["crm.stage"].create({
            "name": "Invoiced test", "is_won": True, "sequence": 72,
        })
        cls.env["ir.config_parameter"].sudo().set_param(
            "crm_lifecycle.paid_stage_id", str(cls.paid.id)
        )

    def _lead(self, days, stage=None):
        lead = self.Lead.create({
            "name": "Synthetic retention case", "type": "opportunity",
            "stage_id": (stage or self.paid).id, "probability": 100,
        })
        lead.flush_recordset()
        self.env.cr.execute(
            "UPDATE crm_lead SET date_last_stage_update = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=days), lead.id),
        )
        lead.invalidate_recordset(["date_last_stage_update"])
        return lead

    def test_archive_and_restore_keep_won(self):
        old = self._lead(31)
        recent = self._lead(29)
        invoice = self._lead(40, self.other)
        pending = self._lead(40)
        pending.activity_schedule("mail.mail_activity_data_todo", user_id=self.env.user.id)
        closed = old.date_closed
        entered = old.date_last_stage_update
        with patch.object(type(old), "_pls_increment_frequencies", autospec=True) as scoring:
            self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 1)
            self.assertFalse(old.active)
            self.assertTrue(old.lifecycle_paid_archived)
            self.assertEqual(old.probability, 100)
            self.assertEqual(old.date_closed, closed)
            self.assertEqual(old.date_last_stage_update, entered)
            self.assertEqual(old.stage_id, self.paid)
            self.assertFalse(old.lost_reason_id)
            self.assertTrue(recent.active and invoice.active and pending.active)
            self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 0)
            self.assertIn(old, self.Lead.search([("probability", "=", 100)]))
            old.action_unarchive()
            self.assertTrue(old.active)
            self.assertFalse(old.lifecycle_paid_archived)
            self.assertEqual(old.probability, 100)
            self.assertEqual(old.date_closed, closed)
            scoring.assert_not_called()

    def test_missing_config_and_native_loss(self):
        candidate = self._lead(40)
        self.env["ir.config_parameter"].sudo().set_param(
            "crm_lifecycle.paid_stage_id", "invalid"
        )
        self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 0)
        self.assertTrue(candidate.active)
        candidate.action_set_lost()
        self.assertFalse(candidate.active)
        self.assertEqual(candidate.probability, 0)
        self.assertFalse(candidate.lifecycle_paid_archived)

    def test_configured_retention_batch_and_invalid_policy(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("crm_lifecycle.retention_days", "10")
        params.set_param("crm_lifecycle.batch_size", "1")
        first, second = self._lead(20), self._lead(20)
        self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 1)
        self.assertEqual(sum(not lead.active for lead in (first, second)), 1)
        params.set_param("crm_lifecycle.batch_size", "invalid")
        self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 0)
        self.assertEqual(sum(not lead.active for lead in (first, second)), 1)

    def test_mixed_restore_and_stage_transition(self):
        paid = self._lead(40)
        lost = self._lead(40, self.other)
        lost.action_set_lost()
        native = self._lead(40, self.other)
        native.action_set_lost()
        native.action_unarchive()
        native_probability = native.probability
        closed = paid.date_closed
        self.assertEqual(self.Lead._cron_lifecycle_archive_paid(), 1)
        (paid | lost).action_unarchive()
        self.assertTrue(paid.active and lost.active)
        self.assertFalse(paid.lifecycle_paid_archived or lost.lifecycle_paid_archived)
        self.assertEqual(paid.probability, 100)
        self.assertEqual(paid.date_closed, closed)
        self.assertEqual(lost.probability, native_probability)
        paid.write({"stage_id": self.other.id})
        self.assertEqual(paid.stage_id, self.other)
        self.assertEqual(paid.date_closed, closed)
        self.assertFalse(paid.lifecycle_paid_archived)

    def test_marker_rejects_non_superuser_write(self):
        from odoo.exceptions import AccessError
        lead = self._lead(40)
        # The superuser bypass flag, not UI readonly, protects direct RPC writes.
        with self.assertRaises(AccessError):
            lead.with_user(self.env.ref("base.user_admin")).write(
                {"lifecycle_paid_archived": True}
            )
        self.assertFalse(lead.lifecycle_paid_archived)
        with self.assertRaises(AccessError):
            self.Lead.with_user(self.env.ref("base.user_admin")).create({
                "name": "Synthetic marker attempt",
                "lifecycle_paid_archived": True,
            })

    def test_cron_requires_superuser(self):
        from odoo.exceptions import AccessError
        lead = self._lead(40)
        with self.assertRaises(AccessError):
            self.Lead.with_user(self.env.ref("base.user_admin"))._cron_lifecycle_archive_paid()
        self.assertTrue(lead.active)
