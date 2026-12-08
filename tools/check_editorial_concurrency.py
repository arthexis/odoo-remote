"""Two real PostgreSQL transactions in disposable CI only."""
from odoo import api, SUPERUSER_ID
from odoo.exceptions import UserError

assert env.cr.dbname == 'editorial_ci'
blog = env['blog.blog'].create({'name':'Synthetic concurrency blog'})
post = env['blog.post'].create({'name':'Synthetic concurrency draft',
    'blog_id':blog.id,'content':'<p>Original</p>','is_published':False})
ident, blog_id = post.id, blog.id
env.cr.commit()
registry = env.registry
try:
    with registry.cursor() as first, registry.cursor() as second:
        a = api.Environment(first, SUPERUSER_ID, {})
        b = api.Environment(second, SUPERUSER_ID, {})
        rev = a['blog.post'].editorial_cas_revision(ident)
        first.execute('SELECT id FROM blog_post WHERE id=%s FOR UPDATE', [ident])
        try:
            b['blog.post'].editorial_content_cas(dict(rev,new_content='<p>Contender</p>'))
        except UserError as exc:
            assert 'Concurrent editorial revision' in str(exc)
        else:
            raise AssertionError('Contending writer was accepted')
        second.execute('SELECT 1')
        assert second.fetchone() == (1,)
        second.rollback()
        a['blog.post'].editorial_content_cas(dict(rev,new_content='<p>Winner</p>'))
        first.commit()
    with registry.cursor() as third:
        c = api.Environment(third, SUPERUSER_ID, {})
        try:
            c['blog.post'].editorial_content_cas(dict(rev,new_content='<p>Stale</p>'))
        except UserError as exc:
            assert 'Stale editorial revision' in str(exc)
        else:
            raise AssertionError('Stale writer was accepted')
        assert c['blog.post'].browse(ident).content == '<p>Winner</p>'
finally:
    with registry.cursor() as cleanup:
        c = api.Environment(cleanup, SUPERUSER_ID, {})
        c['blog.post'].browse(ident).unlink()
        c['blog.blog'].browse(blog_id).unlink()
        cleanup.commit()
print('EDITORIAL_CAS_CONCURRENCY_OK',flush=True)
