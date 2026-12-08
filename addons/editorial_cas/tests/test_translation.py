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
