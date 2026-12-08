"""Synthetic installed-addon acceptance. Executed only by the CI Odoo shell."""
import base64
import json
import os
from datetime import datetime

OLD = 'legacy_lifecycle'
NEW = 'crm_lifecycle'
DBS = {'lifecycle_legacy_ci', 'lifecycle_legacy_restore_ci'}
PREFIX = 'Synthetic upgrade fixture '


def seed(e):
    assert e.cr.dbname == 'lifecycle_legacy_ci'
    stage = e['crm.stage'].create({'name': PREFIX + 'stage', 'is_won': True, 'fold': True})
    e['ir.config_parameter'].set_param(OLD + '.paid_stage_id', stage.id)
    leads = e['crm.lead']
    first = leads.create({'name': PREFIX + 'paid', 'type': 'opportunity', 'stage_id': stage.id})
    second = leads.create({'name': PREFIX + 'active', 'type': 'opportunity', 'stage_id': stage.id})
    first.flush_recordset()
    e.cr.execute('UPDATE crm_lead SET old_marker=true,active=false,probability=100,date_closed=%s WHERE id=%s',
                 (datetime(2026, 1, 1), first.id))
    first.invalidate_recordset()
    second.write({'probability': 100})
    cron = e.ref(OLD + '.cron_archive_paid')
    cron.write({'active': True, 'interval_number': 3, 'interval_type': 'days',
                'nextcall': datetime(2035, 1, 1)})
    e['ir.config_parameter'].set_param('ir_attachment.location', 'file')
    attachment = e['ir.attachment'].create({'name': PREFIX + 'file', 'res_model': 'crm.lead',
                        'res_id': first.id, 'datas': base64.b64encode(b'synthetic backup fixture')})
    assert attachment.store_fname
    e.cr.commit()


def snapshot(e, module):
    field = 'old_marker' if module == OLD else 'lifecycle_paid_archived'
    model = e['crm.lead'].with_context(active_test=False)
    assert field in model._fields
    assert ('lifecycle_paid_archived' if module == OLD else 'old_marker') not in model._fields
    leads = model.search([('name', '=like', PREFIX + '%')], order='id')
    assert len(leads) == 2
    assert any(l[field] and not l.active and l.probability == 100 for l in leads)
    assert any(not l[field] and l.active for l in leads)
    mod = e['ir.module.module'].search([('name', '=', module)])
    assert len(mod) == 1 and mod.state == 'installed'
    field_meta = e['ir.model.fields'].search([('model', '=', 'crm.lead'), ('name', '=', field)])
    assert len(field_meta) == 1
    assert e.ref(module + '.field_crm_lead__' + field).id == field_meta.id
    assert e.ref('base.module_' + module).id == mod.id
    cron = e.ref(module + '.cron_archive_paid')
    assert cron.active and cron.interval_number == 3 and cron.interval_type == 'days'
    assert cron.code == 'model.' + ('_old_cron' if module == OLD else '_cron_lifecycle_archive_paid') + '()'
    assert e.ref(module + '.model_crm_lead').id == e.ref('crm.model_crm_lead').id
    assert e.ref(module + '.cron_archive_paid_ir_actions_server').id == cron.ir_actions_server_id.id
    e.cr.execute('SELECT id,name,model,res_id FROM ir_model_data WHERE module=%s ORDER BY id', (module,))
    xmlids = [(i, name.replace(field, 'marker') if name == 'field_crm_lead__' + field else name, model_name, res_id)
              for i, name, model_name, res_id in e.cr.fetchall()]
    if module == NEW:
        # The current addon also extends mail.activity. Its new model alias
        # is expected, but must point to the canonical model, not replace one
        # of the legacy metadata rows.
        extra = [row for row in xmlids if row[1] == 'model_mail_activity']
        assert len(extra) == 1 and extra[0][2:] == ('ir.model', e.ref('mail.model_mail_activity').id)
        xmlids.remove(extra[0])
    else:
        assert not any(row[1] == 'model_mail_activity' for row in xmlids)
    value = e['ir.config_parameter'].get_param(module + '.paid_stage_id')
    assert int(value) == leads[0].stage_id.id
    attachment = e['ir.attachment'].search([('name', '=', PREFIX + 'file')])
    assert len(attachment) == 1 and attachment.store_fname
    assert base64.b64decode(attachment.datas) == b'synthetic backup fixture'
    data = {'module_id': mod.id, 'field_id': field_meta.id, 'cron_id': cron.id,
            'action_id': cron.ir_actions_server_id.id, 'nextcall': str(cron.nextcall),
            'stage_id': int(value), 'xmlids': xmlids, 'attachment_id': attachment.id,
            'attachment_checksum': attachment.checksum,
            'records': [(l.id, l.name, l.active, bool(l[field]), l.probability,
                         l.stage_id.id, str(l.date_closed)) for l in leads]}
    print('LEGACY_SNAPSHOT ' + json.dumps(data, sort_keys=True))


if 'env' in globals():
    if env.cr.dbname not in DBS:
        raise RuntimeError('Disposable legacy CI database required')
    phase = os.environ['CI_LEGACY_PHASE']
    if phase == 'seed':
        seed(env)
        snapshot(env, OLD)
    elif phase == 'upgraded':
        snapshot(env, NEW)
        paid = env['crm.lead'].with_context(active_test=False).search([('name', '=', PREFIX + 'paid')])
        closed = paid.date_closed
        paid.action_unarchive()
        assert paid.active and not paid.lifecycle_paid_archived and paid.probability == 100
        assert paid.date_closed == closed
        env.cr.rollback()
    elif phase == 'restored':
        assert env.cr.dbname == 'lifecycle_legacy_restore_ci'
        snapshot(env, OLD)
    else:
        raise ValueError('Unknown phase')
