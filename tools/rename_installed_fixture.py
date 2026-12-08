"""Apply the offline rename only to the isolated installed CI fixture."""
import os
import psycopg2
from legacy_rename import Rename, rename

M = Rename('legacy_lifecycle', 'crm_lifecycle', 'old_marker', 'lifecycle_paid_archived',
           'legacy_lifecycle.paid_stage_id', 'crm_lifecycle.paid_stage_id',
           '_old_cron', '_cron_lifecycle_archive_paid')

if __name__ == '__main__':
    conn = psycopg2.connect(dbname='lifecycle_legacy_ci', host='db', user='odoo',
                            password=os.environ['PGPASSWORD'], connect_timeout=5)
    try:
        with conn:
            with conn.cursor() as cr:
                rename(cr, M)
        print('INSTALLED_RENAME_COMMITTED')
    finally:
        conn.close()
