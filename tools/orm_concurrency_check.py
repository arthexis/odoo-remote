"""Run only via Odoo shell against the disposable lifecycle CI database.

Uses independent registry cursors, not TransactionCase's shared test cursor.
"""
from datetime import timedelta
from odoo import api, fields, SUPERUSER_ID
from odoo.exceptions import ValidationError
from psycopg2 import errors


def run(registry):
    def environment(cr):
        cr.execute("SET LOCAL statement_timeout = '5s'")
        cr.execute("SET LOCAL lock_timeout = '1s'")
        return api.Environment(cr, SUPERUSER_ID, {})

    def fixture():
        with registry.cursor() as cr:
            e = environment(cr)
            stage = e['crm.stage'].create({'name': 'Synthetic concurrency paid', 'is_won': True, 'fold': True})
            params = e['ir.config_parameter']
            params.set_param('crm_lifecycle.paid_stage_id', stage.id)
            params.set_param('crm_lifecycle.retention_days', 30)
            lead = e['crm.lead'].create({'name': 'Synthetic concurrent lead', 'type': 'opportunity',
                                        'stage_id': stage.id, 'probability': 100})
            lead.flush_recordset()
            cr.execute('UPDATE crm_lead SET date_last_stage_update = %s WHERE id = %s',
                       (fields.Datetime.now() - timedelta(days=40), lead.id))
            lead_id = lead.id
            cr.commit()
            return lead_id

    def activity(e, lead_id):
        return e['crm.lead'].browse(lead_id).activity_schedule('mail.mail_activity_data_todo', user_id=e.uid)

    # A transaction with a stale snapshot must not archive a lead after a
    # second transaction has committed an activity for it.
    lead_id = fixture()
    with registry.cursor() as stale, registry.cursor() as writer:
        a, b = environment(stale), environment(writer)
        assert a['crm.lead'].browse(lead_id).active
        activity(b, lead_id)
        writer.commit()
        try:
            assert a['crm.lead']._cron_lifecycle_archive_paid() == 0
            stale.commit()
        except errors.SerializationFailure:
            stale.rollback()
    with registry.cursor() as cr:
        e = environment(cr)
        lead = e['crm.lead'].browse(lead_id)
        assert lead.active and lead.activity_ids
        assert e['crm.lead']._cron_lifecycle_archive_paid() == 0
        cr.rollback()

    # A competing archive worker skips the row held by the first worker.
    lead_id = fixture()
    with registry.cursor() as first, registry.cursor() as second:
        a, b = environment(first), environment(second)
        assert a['crm.lead']._cron_lifecycle_archive_paid() == 1
        assert b['crm.lead']._cron_lifecycle_archive_paid() == 0
        second.rollback()
        first.commit()
    # Once paid archive commits, a new pending activity must be refused.
    with registry.cursor() as cr:
        e = environment(cr)
        assert e['crm.lead'].browse(lead_id).lifecycle_paid_archived
        try:
            activity(e, lead_id)
        except ValidationError:
            cr.rollback()
        else:
            raise AssertionError('activity admitted on paid archived opportunity')
    print('CRM_CONCURRENCY_OK')


# The Odoo shell injects env. Refuse execution in any other context, and
# restrict committed synthetic fixtures to the dedicated CI database.
if 'env' in globals():
    if env.cr.dbname != 'lifecycle_ci':
        raise RuntimeError('Disposable lifecycle_ci database required')
    env.cr.rollback()
    run(env.registry)
