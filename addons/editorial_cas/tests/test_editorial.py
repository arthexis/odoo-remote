from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class EditorialCAS(TransactionCase):
    def setUp(self):
        super().setUp()
        self.blog = self.env['blog.blog'].create({'name': 'Synthetic editorial blog'})
        self.post = self.env['blog.post'].create({'blog_id': self.blog.id,
            'name': 'Synthetic draft', 'content': '<p>Original</p>', 'is_published': False})
        self.api = self.env['blog.post']

    def test_update_and_stale(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        result = self.api.editorial_content_cas(dict(rev, new_content='<p>Changed</p>'))
        self.assertNotEqual(rev['content_sha256'], result['content_sha256'])
        self.assertEqual(rev['metadata_sha256'], result['metadata_sha256'])
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev, new_content='<p>Other</p>'))
        self.assertEqual(self.post.content, '<p>Changed</p>')

    def test_metadata_change(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        self.post.name = 'Renamed'
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev, new_content='<p>Other</p>'))
        self.assertEqual(self.post.content, '<p>Original</p>')

    def test_native_sanitizer_rollback(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev, new_content='<p>Changed</p><script>alert(1)</script>'))
        self.assertEqual(self.api.editorial_cas_revision(self.post.id), rev)

    def test_denied(self):
        user = self.env['res.users'].create({'name':'Synthetic reader', 'login':'editorial-reader',
            'groups_id':[(6,0,[self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            self.api.with_user(user).editorial_cas_revision(self.post.id)
        with self.assertRaises(AccessError):
            self.api.with_user(user).editorial_content_cas({})

    def test_translation_context_and_stored_translation_rejected(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        with self.assertRaisesRegex(UserError, 'source-language'):
            self.api.with_context(lang='fr_FR').editorial_cas_revision(self.post.id)
        self.post.flush_recordset()
        self.env.cr.execute(
            "UPDATE blog_post SET content = content || jsonb_build_object('fr_FR', %s::text) WHERE id=%s",
            ['<p>Traduction</p>', self.post.id])
        self.post.invalidate_recordset()
        with self.assertRaisesRegex(UserError, 'Translated or unavailable'):
            self.api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.env.cr.execute('SELECT content FROM blog_post WHERE id=%s', [self.post.id])
        self.assertEqual(self.env.cr.fetchone()[0]['fr_FR'], '<p>Traduction</p>')

    def test_privileged_sanitization(self):
        admin = self.env['res.users'].create({'name':'Synthetic editor','login':'editorial-admin',
            'groups_id':[(6,0,[self.env.ref('base.group_system').id,
                self.env.ref('website.group_website_designer').id,
                self.env.ref('base.group_sanitize_override').id])]})
        api = self.api.with_user(admin)
        rev = api.editorial_cas_revision(self.post.id)
        for html in ('<p onclick="alert(1)">Changed</p>', '<script>alert(1)</script>',
                     '<a href="javascript:alert(1)">Click</a>'):
            with self.assertRaises(UserError):
                api.editorial_content_cas(dict(rev,new_content=html))
            self.assertEqual(api.editorial_cas_revision(self.post.id),rev)

    def test_record_rule_denial(self):
        admin = self.env['res.users'].create({'name':'Restricted editor','login':'editorial-restricted',
            'groups_id':[(6,0,[self.env.ref('base.group_system').id,
                self.env.ref('website.group_website_designer').id])]})
        api = self.api.with_user(admin)
        rev = api.editorial_cas_revision(self.post.id)
        self.env['ir.rule'].create({'name':'Synthetic deny editorial record',
            'model_id':self.env['ir.model']._get('blog.post').id,
            'domain_force':"[('id','=',0)]"})
        with self.assertRaises(AccessError):
            api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.assertEqual(self.post.content,'<p>Original</p>')

    def test_readback_rollback_after_actual_write(self):
        from unittest.mock import patch
        rev = self.api.editorial_cas_revision(self.post.id)
        original = type(self.post).write
        def changed_metadata(record, vals):
            return original(record, dict(vals, name='Unexpected rename'))
        with patch.object(type(self.post), 'write', changed_metadata):
            with self.assertRaisesRegex(UserError, 'readback mismatch'):
                self.api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.assertEqual(self.api.editorial_cas_revision(self.post.id), rev)

    def test_published_and_invalid_revision(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev, new_content='<p>Changed</p>', extra=True))
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev, new_content='x'*65537))
        self.post.is_published = True
        with self.assertRaises(UserError):
            self.api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.assertEqual(self.post.content,'<p>Original</p>')

    def test_native_acl_read_and_write_independently(self):
        admin = self.env['res.users'].create({
            'name':'ACL editor', 'login':'editorial-acl',
            'groups_id':[(6,0,[self.env.ref('base.group_system').id,
                self.env.ref('website.group_website_designer').id])]})
        api = self.api.with_user(admin)
        self.assertFalse(api.env.su)
        rev = api.editorial_cas_revision(self.post.id)
        access = self.env['ir.model.access'].search([('model_id.model','=','blog.post')])
        self.assertTrue(access)
        for permission in ('perm_read', 'perm_write'):
            original = {a.id:a[permission] for a in access}
            access.write({permission:False})
            self.assertFalse(api.check_access_rights(permission[5:], raise_exception=False))
            with self.assertRaises(AccessError):
                api.editorial_cas_revision(self.post.id)
            with self.assertRaises(AccessError):
                api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
            for a in access:
                a.write({permission:original[a.id]})
        self.assertEqual(api.editorial_cas_revision(self.post.id),rev)
        result = api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.assertEqual(result['metadata_sha256'],rev['metadata_sha256'])
        self.assertEqual(self.post.content,'<p>Changed</p>')

    def test_stored_metadata_translation_is_protected(self):
        rev = self.api.editorial_cas_revision(self.post.id)
        self.post.flush_recordset()
        self.env.cr.execute(
            "UPDATE blog_post SET name = name || jsonb_build_object('fr_FR', %s::text) WHERE id=%s",
            ['Titre', self.post.id])
        self.post.invalidate_recordset()
        with self.assertRaisesRegex(UserError,'Stale editorial revision'):
            self.api.editorial_content_cas(dict(rev,new_content='<p>Changed</p>'))
        self.assertEqual(self.post.content,'<p>Original</p>')
        fresh = self.api.editorial_cas_revision(self.post.id)
        self.assertNotEqual(fresh['metadata_sha256'],rev['metadata_sha256'])
        self.api.editorial_content_cas(dict(fresh,new_content='<p>Changed</p>'))
        self.env.cr.execute('SELECT name FROM blog_post WHERE id=%s',[self.post.id])
        self.assertEqual(self.env.cr.fetchone()[0]['fr_FR'],'Titre')
