"""Narrow offline Odoo 16 lifecycle rename; caller owns the transaction.

This is not a general Odoo upgrade framework. Stop all Odoo workers and
verify an external database/addon backup before using it. The operation
supports a single installed legacy lifecycle addon without dependants.
No commits, registry reloads, or network connections are made here.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Rename:
    old_module: str
    new_module: str
    old_field: str
    new_field: str
    old_parameter: str
    new_parameter: str
    old_method: str
    new_method: str

    def validate(self):
        for name in (self.old_module, self.new_module, self.old_field,
                     self.new_field, self.old_method, self.new_method):
            if not isinstance(name, str) or not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', name):
                raise ValueError('Invalid identifier')
        if self.old_module == self.new_module or self.old_field == self.new_field or self.old_method == self.new_method:
            raise ValueError('Mapping must change identifiers')
        for module, key in ((self.old_module, self.old_parameter), (self.new_module, self.new_parameter)):
            if not isinstance(key, str) or not key.startswith(module + '.') or len(key) > 200:
                raise ValueError('Invalid parameter mapping')


def _one(cr, sql, args=()):
    cr.execute(sql, args)
    rows = cr.fetchall()
    if len(rows) != 1:
        raise ValueError('Expected exactly one source metadata row')
    return rows[0]


def _absent(cr, sql, args):
    cr.execute(sql, args)
    if cr.fetchone() is not None:
        raise ValueError('Destination collision or unsupported dependent metadata')


def rename(cr, mapping):
    """Rename inside the caller's PostgreSQL transaction, or raise.

    On any exception the caller must roll back the entire transaction.
    A successful call is not an accepted registry upgrade. Preserve the
    external backup for post-upgrade rollback; inverse renames alone cannot
    reverse arbitrary Odoo module-upgrade effects.
    """
    m = mapping
    m.validate()
    # Fail rather than wait for active users: this tool is offline only.
    cr.execute('LOCK TABLE crm_lead, ir_module_module, ir_module_module_dependency, '
               'ir_model_fields, ir_model_data, ir_config_parameter, ir_cron, '
               'ir_act_server IN ACCESS EXCLUSIVE MODE NOWAIT')
    module_id, state = _one(cr, 'SELECT id, state FROM ir_module_module WHERE name=%s', (m.old_module,))
    if state != 'installed':
        raise ValueError('Legacy module must be installed')
    _absent(cr, 'SELECT id FROM ir_module_module WHERE name=%s', (m.new_module,))
    _absent(cr, 'SELECT id FROM ir_module_module_dependency WHERE name IN (%s,%s)',
            (m.old_module, m.new_module))
    field_id, = _one(cr, 'SELECT id FROM ir_model_fields WHERE model=%s AND name=%s', ('crm.lead', m.old_field))
    _absent(cr, 'SELECT id FROM ir_model_fields WHERE model=%s AND name=%s', ('crm.lead', m.new_field))
    _one(cr, 'SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() '
             'AND table_name=%s AND column_name=%s AND data_type=%s', ('crm_lead', m.old_field, 'boolean'))
    _absent(cr, 'SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() '
                'AND table_name=%s AND column_name=%s', ('crm_lead', m.new_field))
    parameter_id, = _one(cr, 'SELECT id FROM ir_config_parameter WHERE key=%s', (m.old_parameter,))
    _absent(cr, 'SELECT id FROM ir_config_parameter WHERE key=%s', (m.new_parameter,))
    _absent(cr, 'SELECT id FROM ir_model_data WHERE module=%s OR (module=%s AND name=%s)',
            (m.new_module, 'base', 'module_' + m.new_module))
    module_xml, = _one(cr, 'SELECT id FROM ir_model_data WHERE module=%s AND name=%s AND model=%s AND res_id=%s',
                       ('base', 'module_' + m.old_module, 'ir.module.module', module_id))
    field_xml, = _one(cr, 'SELECT id FROM ir_model_data WHERE module=%s AND name=%s AND model=%s AND res_id=%s',
                      (m.old_module, 'field_crm_lead__' + m.old_field, 'ir.model.fields', field_id))
    cron_xml, cron_id = _one(cr, 'SELECT id, res_id FROM ir_model_data WHERE module=%s AND name=%s AND model=%s',
                            (m.old_module, 'cron_archive_paid', 'ir.cron'))
    action_id, active, interval, unit = _one(cr, 'SELECT ir_actions_server_id,active,interval_number,interval_type FROM ir_cron WHERE id=%s', (cron_id,))
    # Odoo creates a module-local alias for inherited model metadata on install.
    # Admit only the alias that resolves to the same canonical CRM model.
    cr.execute('SELECT id,name,model,res_id FROM ir_model_data WHERE module=%s AND id NOT IN (%s,%s)',
               (m.old_module, field_xml, cron_xml))
    aliases = cr.fetchall()
    for _, name, model, res_id in aliases:
        if (name, model) == ('cron_archive_paid_ir_actions_server', 'ir.actions.server'):
            if res_id != action_id:
                raise ValueError('Cron action alias does not match cron action')
            continue
        if (name, model) != ('model_crm_lead', 'ir.model'):
            raise ValueError('Unsupported additional source metadata')
        canonical, = _one(cr, 'SELECT res_id FROM ir_model_data WHERE module=%s AND name=%s AND model=%s',
                          ('crm', 'model_crm_lead', 'ir.model'))
        if canonical != res_id:
            raise ValueError('Inherited model alias does not match canonical model')
    _absent(cr, 'SELECT id FROM ir_model_data WHERE model=%s AND res_id=%s AND id<>%s',
            ('ir.model.fields', field_id, field_xml))
    _one(cr, 'SELECT id FROM ir_act_server WHERE id=%s AND code=%s', (action_id, 'model.' + m.old_method + '()'))
    # Identifier interpolation is safe only after the strict ASCII validation.
    cr.execute(f'ALTER TABLE crm_lead RENAME COLUMN "{m.old_field}" TO "{m.new_field}"')
    cr.execute('UPDATE ir_model_fields SET name=%s WHERE id=%s', (m.new_field, field_id))
    cr.execute('UPDATE ir_module_module SET name=%s WHERE id=%s', (m.new_module, module_id))
    cr.execute('UPDATE ir_model_data SET name=%s WHERE id=%s', ('module_' + m.new_module, module_xml))
    cr.execute('UPDATE ir_model_data SET module=%s,name=%s WHERE id=%s',
               (m.new_module, 'field_crm_lead__' + m.new_field, field_xml))
    cr.execute('UPDATE ir_model_data SET module=%s WHERE id=%s', (m.new_module, cron_xml))
    for alias_id, _, _, _ in aliases:
        cr.execute('UPDATE ir_model_data SET module=%s WHERE id=%s', (m.new_module, alias_id))
    cr.execute('UPDATE ir_config_parameter SET key=%s WHERE id=%s', (m.new_parameter, parameter_id))
    cr.execute('UPDATE ir_act_server SET code=%s WHERE id=%s', ('model.' + m.new_method + '()', action_id))
    return {'module_id': module_id, 'field_id': field_id, 'cron_id': cron_id,
            'cron': (active, interval, unit)}
