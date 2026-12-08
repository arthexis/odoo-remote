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

# Exercise the actual native translation writer and CAS across separate
# database transactions, including a competing source-language term edit.
with registry.cursor() as setup:
    e = api.Environment(setup, SUPERUSER_ID, {})
    e['res.lang']._activate_lang('fr_FR')
    blog = e['blog.blog'].create({'name':'Synthetic multilingual concurrency'})
    post = e['blog.post'].create({'name':'Synthetic multilingual draft',
        'blog_id':blog.id,'content':'<p>Original</p>','is_published':False})
    assert post.update_field_translations('content',{'fr_FR':{'Original':'Bonjour'}})
    post.flush_recordset()
    setup.execute("UPDATE blog_post SET content=content || jsonb_build_object('de_DE', %s::text) WHERE id=%s",
                  ['<p>Hallo</p>',post.id])
    ident, blog_id = post.id, blog.id
    setup.commit()


def reject(call, message):
    try:
        call()
    except UserError as exc:
        assert message in str(exc), str(exc)
    else:
        raise AssertionError('Unexpected competing or stale write accepted')


def contents(cr):
    cr.execute('SELECT content FROM blog_post WHERE id=%s',[ident])
    return cr.fetchone()[0]


try:
    with registry.cursor() as first, registry.cursor() as second:
        a = api.Environment(first, SUPERUSER_ID, {})
        b = api.Environment(second, SUPERUSER_ID, {})
        aa, bb = a['blog.post'], b['blog.post']
        rev = aa.editorial_translation_revision(ident,'fr_FR')
        request = dict(rev,old_term='Bonjour',new_term='Salut',expected_html='<p>Salut</p>')
        before = contents(first)
        aa.editorial_translation_cas(request)
        reject(lambda: bb.editorial_translation_cas(request),'Concurrent editorial revision')
        second.execute('SELECT 1')
        assert second.fetchone() == (1,)
        second.rollback()
        assert contents(first) == dict(before,fr_FR='<p>Salut</p>')
        first.commit()
    with registry.cursor() as first, registry.cursor() as second:
        a = api.Environment(first, SUPERUSER_ID, {})
        b = api.Environment(second, SUPERUSER_ID, {})
        aa, bb = a['blog.post'], b['blog.post']
        reject(lambda: aa.editorial_translation_cas(request),'Stale translation revision')
        rev = aa.editorial_translation_revision(ident,'fr_FR')
        request = dict(rev,old_term='Salut',new_term='Bonjour',expected_html='<p>Bonjour</p>')
        before = contents(first)
        assert aa.browse(ident).update_field_translations('content',{'en_US':{'Original':'Revised'}})
        aa.browse(ident).flush_recordset()
        reject(lambda: bb.editorial_translation_cas(request),'Concurrent editorial revision')
        second.rollback()
        assert contents(first) == dict(before,en_US='<p>Revised</p>')
        first.commit()
    with registry.cursor() as third:
        c = api.Environment(third, SUPERUSER_ID, {})
        reject(lambda: c['blog.post'].editorial_translation_cas(request),'Stale translation revision')
        assert contents(third) == dict(before,en_US='<p>Revised</p>')
finally:
    with registry.cursor() as cleanup:
        c = api.Environment(cleanup, SUPERUSER_ID, {})
        c['blog.post'].browse(ident).unlink()
        c['blog.blog'].browse(blog_id).unlink()
        cleanup.commit()
print('EDITORIAL_TRANSLATION_CONCURRENCY_OK',flush=True)
