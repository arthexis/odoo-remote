from unittest.mock import patch
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class EditorialTranslationCAS(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env['res.lang']._activate_lang('fr_FR')
        blog = self.env['blog.blog'].create({'name':'Synthetic translation blog'})
        self.post = self.env['blog.post'].create({'blog_id':blog.id,
            'name':'Synthetic draft','content':'<p>Original</p>','is_published':False})
        self.api = self.env['blog.post']
        self.assertTrue(self.post.update_field_translations('content',
            {'fr_FR':{'Original':'Bonjour'}}))
        self.post.flush_recordset()
        self.env.cr.execute("UPDATE blog_post SET content=content || jsonb_build_object('de_DE', %s::text) WHERE id=%s",
                            ['<p>Hallo</p>',self.post.id])
        self.post.invalidate_recordset()

    def stored(self):
        self.post.flush_recordset()
        self.env.cr.execute('SELECT content FROM blog_post WHERE id=%s',[self.post.id])
        return self.env.cr.fetchone()[0]

    def request(self):
        return dict(self.api.editorial_translation_revision(self.post.id,'fr_FR'),
                    old_term='Bonjour',new_term='Salut',expected_html='<p>Salut</p>')

    def test_exact_preservation_and_stale(self):
        before = self.stored()
        request = self.request()
        self.api.editorial_translation_cas(request)
        self.assertEqual(self.stored(),dict(before,fr_FR='<p>Salut</p>'))
        with self.assertRaisesRegex(UserError,'Stale translation'):
            self.api.editorial_translation_cas(request)
        with self.assertRaises(UserError):
            self.api.editorial_cas_revision(self.post.id)

    def test_invalid_language_and_expected_html(self):
        for lang in ('de_DE','en_US','es_ES'):
            with self.assertRaises(UserError):
                self.api.editorial_translation_revision(self.post.id,lang)
        before = self.stored()
        request = self.request()
        for edits in ({'expected_html':'<p>Other</p>'},
                      {'new_term':'<script>alert(1)</script>'},
                      {'old_term':'Missing'},
                      {'expected_html':'<p onclick="alert(1)">Salut</p>'}):
            with self.assertRaises(UserError):
                self.api.editorial_translation_cas(dict(request,**edits))
            self.assertEqual(self.stored(),before)

    def test_rollback_collateral_translation_change(self):
        request = self.request()
        before = self.stored()
        original = type(self.post).update_field_translations
        def corrupt(record, field, translations):
            result = original(record,field,translations)
            record.flush_recordset()
            record.env.cr.execute("UPDATE blog_post SET content=content-'de_DE' WHERE id=%s",[record.id])
            record.invalidate_recordset()
            return result
        with patch.object(type(self.post),'update_field_translations',corrupt):
            with self.assertRaisesRegex(UserError,'Translation readback mismatch'):
                self.api.editorial_translation_cas(request)
        self.assertEqual(self.stored(),before)
        self.assertEqual(self.request(),request)

    def test_denied(self):
        user = self.env['res.users'].create({'name':'Synthetic reader','login':'translation-reader',
            'groups_id':[(6,0,[self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            self.api.with_user(user).editorial_translation_revision(self.post.id,'fr_FR')
        with self.assertRaises(AccessError):
            self.api.with_user(user).editorial_translation_cas(self.request())

    def test_other_language_change_stales_revision(self):
        request = self.request()
        self.env.cr.execute("UPDATE blog_post SET content=content || jsonb_build_object('de_DE', %s::text) WHERE id=%s",
                            ['<p>Neu</p>', self.post.id])
        self.post.invalidate_recordset()
        before = self.stored()
        with self.assertRaisesRegex(UserError,'Stale translation'):
            self.api.editorial_translation_cas(request)
        self.assertEqual(self.stored(),before)

    def test_active_non_target_and_ambiguous_terms(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.post.update_field_translations('content',{'es_ES':{'Original':'Hola'}})
        before = self.stored()
        self.assertEqual(before['es_ES'],'<p>Hola</p>')
        self.api.editorial_translation_cas(self.request())
        self.assertEqual(self.stored(),dict(before,fr_FR='<p>Salut</p>'))
        self.env.cr.execute("UPDATE blog_post SET content=content || jsonb_build_object('fr_FR', %s::text) WHERE id=%s",
                            ['<p>Salut</p><p>Salut</p>',self.post.id])
        self.post.invalidate_recordset()
        before = self.stored()
        rev = self.api.editorial_translation_revision(self.post.id,'fr_FR')
        with self.assertRaisesRegex(UserError,'ambiguous translation term'):
            self.api.editorial_translation_cas(dict(rev,old_term='Salut',
                new_term='Bonjour',expected_html='<p>Bonjour</p><p>Bonjour</p>'))
        self.assertEqual(self.stored(),before)

    def test_resource_and_revision_bounds(self):
        rev = self.request()
        before = self.stored()
        for changes in ({'new_term':'x'*4097}, {'expected_html':'x'*65537},
                        {'translations_sha256':'x'*65}, {'write_date':False},
                        {'new_term':chr(0xd800)}):
            with self.assertRaises(UserError):
                self.api.editorial_translation_cas(dict(rev,**changes))
            self.assertEqual(self.stored(),before)
        self.env.cr.execute("UPDATE blog_post SET content=content || jsonb_build_object('de_DE', %s::text) WHERE id=%s",
                            ['x'*65537,self.post.id])
        self.post.invalidate_recordset()
        with self.assertRaisesRegex(UserError,'resource bounds'):
            self.api.editorial_translation_revision(self.post.id,'fr_FR')

    def test_native_acl_and_record_rule(self):
        admin = self.env['res.users'].create({'name':'Synthetic admin','login':'translation-admin',
            'groups_id':[(6,0,[self.env.ref('base.group_system').id,
                self.env.ref('website.group_website_designer').id])]})
        api = self.api.with_user(admin)
        rev = dict(api.editorial_translation_revision(self.post.id,'fr_FR'),
                   old_term='Bonjour',new_term='Salut',expected_html='<p>Salut</p>')
        before = self.stored()
        access = self.env['ir.model.access'].search([('model_id.model','=','blog.post')])
        for permission in ('perm_read','perm_write'):
            original = {a.id:a[permission] for a in access}
            access.write({permission:False})
            with self.assertRaises(AccessError):
                api.editorial_translation_cas(rev)
            for a in access:
                a.write({permission:original[a.id]})
        self.env['ir.rule'].create({'name':'Synthetic translation deny',
            'model_id':self.env['ir.model']._get('blog.post').id,
            'domain_force':"[('id','=',0)]"})
        with self.assertRaises(AccessError):
            api.editorial_translation_cas(rev)
        self.assertEqual(self.stored(),before)

    def test_privileged_html_and_field_access(self):
        admin = self.env['res.users'].create({'name':'Privileged editor','login':'translation-privileged',
            'groups_id':[(6,0,[self.env.ref('base.group_system').id,
                self.env.ref('website.group_website_designer').id,
                self.env.ref('base.group_sanitize_override').id])]})
        api = self.api.with_user(admin)
        rev = dict(api.editorial_translation_revision(self.post.id,'fr_FR'),
                   old_term='Bonjour',new_term='Salut',expected_html='<p>Salut</p>')
        before = self.stored()
        for html in ('<p onclick="alert(1)">Salut</p>',
                     '<a href="javascript:alert(1)">Salut</a>',
                     '<p>Salut</p><script>alert(1)</script>'):
            with self.assertRaises(UserError):
                api.editorial_translation_cas(dict(rev,expected_html=html))
            self.assertEqual(self.stored(),before)
        self.assertFalse(admin.has_group('base.group_portal'))
        with patch.object(self.post._fields['content'],'groups','base.group_portal'):
            with self.assertRaises(AccessError):
                api.editorial_translation_revision(self.post.id,'fr_FR')
            with self.assertRaises(AccessError):
                api.editorial_translation_cas(rev)
        api.editorial_translation_cas(rev)
        self.assertEqual(self.stored(),dict(before,fr_FR='<p>Salut</p>'))

    def test_map_entry_and_aggregate_bounds(self):
        import json
        before = self.stored()
        for extra in ({'x%02d'%i:'<p>A</p>' for i in range(33)},
                      {'x%02d'%i:'x'*60000 for i in range(20)}):
            self.env.cr.execute('UPDATE blog_post SET content=%s::jsonb WHERE id=%s',
                                [json.dumps(dict(before,**extra)),self.post.id])
            self.post.invalidate_recordset()
            with self.assertRaisesRegex(UserError,'resource bounds'):
                self.api.editorial_translation_revision(self.post.id,'fr_FR')
