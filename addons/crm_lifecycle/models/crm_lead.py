import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)
_PAID_STAGE_KEY = "crm_lifecycle.paid_stage_id"


def _positive_config(value, default):
    if value in (None, False, ""):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number <= 100000 else None


class CrmLead(models.Model):
    _inherit = "crm.lead"

    lifecycle_paid_archived = fields.Boolean(
        string="Archived after payment", readonly=True, copy=False, index=True,
        help="Completed opportunity archived by the paid retention policy, not a loss.",
    )

    @api.model
    def _lifecycle_paid_stage(self):
        value = self.env["ir.config_parameter"].sudo().get_param(_PAID_STAGE_KEY)
        try:
            stage_id = int(value or 0)
        except (TypeError, ValueError):
            return self.env["crm.stage"]
        stage = self.env["crm.stage"].browse(stage_id).exists()
        return stage if stage and stage.is_won and stage.fold and not stage.team_id else self.env["crm.stage"]

    def _handle_won_lost(self, vals):
        # Odoo 16 normally counts every archive as a lost opportunity, even
        # if the original stage is won. Skip only our paid archive/restore.
        neutral = self.browse()
        if "stage_id" not in vals:
            if vals.get("active") is False and vals.get("lifecycle_paid_archived") is True:
                paid = self._lifecycle_paid_stage()
                neutral = self.filtered(lambda lead: (
                    lead.active and paid and lead.stage_id == paid
                    and lead.probability == 100 and not lead.lost_reason_id
                ))
            elif vals.get("active") is True:
                neutral = self.filtered(lambda lead: (
                    not lead.active and lead.lifecycle_paid_archived
                    and lead.stage_id.is_won and lead.probability == 100
                ))
        remaining = self - neutral
        if remaining:
            return super(CrmLead, remaining)._handle_won_lost(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any("lifecycle_paid_archived" in vals for vals in vals_list):
            raise AccessError("The paid archive marker is managed by the lifecycle job.")
        return super().create(vals_list)

    def write(self, vals):
        if "lifecycle_paid_archived" in vals and not self.env.su:
            raise AccessError("The paid archive marker is managed by the lifecycle job.")
        # A manually restored paid archive is again an ordinary active lead.
        # Split mixed batches so regular lost opportunities keep native behavior.
        if vals.get("active") is True:
            restored = self.filtered("lifecycle_paid_archived")
            if restored:
                # Native unarchive may recompute date_closed to the current
                # time. Preserve the original sale date only for a neutral
                # restore, not an explicitly requested business transition.
                closed_dates = {}
                if not set(vals).intersection({'stage_id', 'probability', 'lost_reason_id', 'date_closed'}):
                    closed_dates = {lead.id: lead.date_closed for lead in restored
                                    if not lead.active and lead.stage_id.is_won and lead.probability == 100}
                result = super(CrmLead, restored).write(
                    dict(vals, lifecycle_paid_archived=False)
                )
                for lead in restored:
                    if lead.id in closed_dates and lead.date_closed != closed_dates[lead.id]:
                        result = super(CrmLead, lead).write({'date_closed': closed_dates[lead.id]}) and result
                remaining = self - restored
                if remaining:
                    result = super(CrmLead, remaining).write(vals) and result
                return result
        return super().write(vals)

    def toggle_active(self):
        # Native toggle_active recomputes probabilities after write() and
        # may therefore reset date_closed a second time. Keep the original
        # date for restored paid wins, while leaving native loss paths alone.
        closed_dates = {lead.id: lead.date_closed for lead in self
                        if not lead.active and lead.lifecycle_paid_archived
                        and lead.stage_id.is_won and lead.probability == 100}
        result = super().toggle_active()
        for lead in self:
            if (lead.id in closed_dates and lead.active and lead.stage_id.is_won
                    and lead.probability == 100 and lead.date_closed != closed_dates[lead.id]):
                super(CrmLead, lead).write({'date_closed': closed_dates[lead.id]})
        return result

    @api.model
    def _cron_lifecycle_archive_paid(self):
        if not self.env.su:
            raise AccessError("The lifecycle job requires the configured superuser.")
        paid = self._lifecycle_paid_stage()
        if not paid:
            _logger.warning("Paid archive disabled: invalid or missing configured stage")
            return 0

        params = self.env["ir.config_parameter"].sudo()
        retention = _positive_config(params.get_param("crm_lifecycle.retention_days"), 30)
        batch = _positive_config(params.get_param("crm_lifecycle.batch_size"), 100)
        if retention is None or batch is None:
            _logger.warning("Paid archive disabled: invalid retention or batch configuration")
            return 0
        cutoff = fields.Datetime.now() - timedelta(days=retention)
        domain = [
            ("active", "=", True),
            ("type", "=", "opportunity"),
            ("stage_id", "=", paid.id),
            ("probability", "=", 100),
            ("lost_reason_id", "=", False),
            ("lifecycle_paid_archived", "=", False),
            ("date_last_stage_update", "!=", False),
            ("date_last_stage_update", "<=", cutoff),
            ("activity_ids", "=", False),
        ]
        leads = self.search(domain, order="date_last_stage_update,id", limit=batch)
        count = 0
        for lead in leads:
            # Skip in-flight edits and recheck after locking the opportunity.
            self.env.cr.execute(
                "SELECT id FROM crm_lead WHERE id = %s FOR UPDATE SKIP LOCKED",
                (lead.id,),
            )
            if not self.env.cr.fetchone():
                continue
            lead.invalidate_recordset()
            if not self.search_count(domain + [("id", "=", lead.id)]):
                continue
            closed_at = lead.date_closed
            # Do not use action_archive()/toggle_active(): they zero probability.
            lead.write({"active": False, "lifecycle_paid_archived": True})
            # Native write resets date_closed on archive; preserve the sale date.
            if lead.date_closed != closed_at:
                lead.write({"date_closed": closed_at})
            if lead.active or lead.probability != 100 or lead.date_closed != closed_at:
                raise RuntimeError("Paid archive failed to preserve commercial result")
            count += 1
        _logger.info("Paid archive: %s opportunities archived", count)
        return count
