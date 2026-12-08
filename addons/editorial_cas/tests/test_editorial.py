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
