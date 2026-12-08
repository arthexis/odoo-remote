"""Exercise SQL rename and rollback on a disposable synthetic PostgreSQL schema."""
import os
import psycopg2
from legacy_rename import Rename, rename

M = Rename('legacy_lifecycle', 'crm_lifecycle', 'old_marker', 'lifecycle_paid_archived',
           'legacy_lifecycle.paid_stage_id', 'crm_lifecycle.paid_stage_id',
           '_old_cron', '_cron_lifecycle_archive_paid')

SCHEMA = '''
CREATE TABLE crm_lead (id integer PRIMARY KEY, old_marker boolean, active boolean, probability integer);
CREATE TABLE ir_module_module (id integer PRIMARY KEY, name text UNIQUE, state text);
CREATE TABLE ir_module_module_dependency (id integer PRIMARY KEY, name text);
CREATE TABLE ir_model_fields (id integer PRIMARY KEY, model text, name text, UNIQUE(model,name));
CREATE TABLE ir_model_data (id integer PRIMARY KEY, module text, name text, model text, res_id integer, UNIQUE(module,name));
CREATE TABLE ir_config_parameter (id integer PRIMARY KEY, key text UNIQUE, value text);
CREATE TABLE ir_cron (id integer PRIMARY KEY, ir_actions_server_id integer, active boolean, interval_number integer, interval_type text);
CREATE TABLE ir_act_server (id integer PRIMARY KEY, code text);
INSERT INTO crm_lead VALUES (1,true,false,100),(2,false,true,0),(3,NULL,true,100);
INSERT INTO ir_module_module VALUES (11,'legacy_lifecycle','installed');
INSERT INTO ir_module_module_dependency VALUES (12,'crm');
INSERT INTO ir_model_fields VALUES (21,'crm.lead','old_marker');
INSERT INTO ir_model_data VALUES (31,'base','module_legacy_lifecycle','ir.module.module',11),
 (32,'legacy_lifecycle','field_crm_lead__old_marker','ir.model.fields',21),
 (33,'legacy_lifecycle','cron_archive_paid','ir.cron',41);
INSERT INTO ir_config_parameter VALUES (51,'legacy_lifecycle.paid_stage_id','123');
INSERT INTO ir_cron VALUES (41,61,true,3,'days');
INSERT INTO ir_act_server VALUES (61,'model._old_cron()');
'''


def snapshot(cr, after=False):
    field = M.new_field if after else M.old_field
    cr.execute(f'SELECT id,"{field}",active,probability FROM crm_lead ORDER BY id')
    records = cr.fetchall()
    assert records == [(1,True,False,100),(2,False,True,0),(3,None,True,100)]
    cr.execute('SELECT id,name,state FROM ir_module_module')
    assert cr.fetchone() == (11, M.new_module if after else M.old_module, 'installed')
    cr.execute('SELECT id,name FROM ir_model_fields')
    assert cr.fetchone() == (21, field)
    cr.execute('SELECT id,key,value FROM ir_config_parameter')
    assert cr.fetchone() == (51, M.new_parameter if after else M.old_parameter, '123')
    cr.execute('SELECT * FROM ir_cron')
    assert cr.fetchone() == (41,61,True,3,'days')
    cr.execute('SELECT code FROM ir_act_server')
    assert cr.fetchone() == ('model.' + (M.new_method if after else M.old_method) + '()',)
    module = M.new_module if after else M.old_module
    cr.execute('SELECT id,module,name,model,res_id FROM ir_model_data ORDER BY id')
    assert cr.fetchall() == [(31,'base','module_'+module,'ir.module.module',11),
                             (32,module,'field_crm_lead__'+field,'ir.model.fields',21),
                             (33,module,'cron_archive_paid','ir.cron',41)]


def run():
    # The workflow creates this separate disposable database on its private network.
    conn = psycopg2.connect(dbname='lifecycle_rename_ci', host='db', user='odoo',
                            password=os.environ['PGPASSWORD'], connect_timeout=5)
    try:
        with conn.cursor() as cr:
            cr.execute(SCHEMA)
        conn.commit()
        with conn.cursor() as cr:
            snapshot(cr)
            rename(cr, M)
            snapshot(cr, True)
        conn.rollback()  # transaction failure recovery, including transactional DDL
        with conn.cursor() as cr:
            snapshot(cr)
            cr.execute("INSERT INTO ir_module_module VALUES (99,'crm_lifecycle','uninstalled')")
            try:
                rename(cr, M)
            except ValueError:
                snapshot(cr)
            else:
                raise AssertionError('collision was not rejected')
        conn.rollback()
        with conn.cursor() as cr:
            assert rename(cr, M)['cron'] == (True,3,'days')
            snapshot(cr, True)
        conn.commit()
        with conn.cursor() as cr:
            snapshot(cr, True)
            try:
                rename(cr, M)
            except ValueError:
                snapshot(cr, True)
            else:
                raise AssertionError('repeated rename was not rejected')
        conn.rollback()
        print('CRM_RENAME_TRANSACTION_OK')
    finally:
        conn.close()


if __name__ == '__main__':
    run()
