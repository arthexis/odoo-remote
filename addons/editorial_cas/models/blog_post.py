"""Draft-only optimistic content editing with transactional readback."""
import hashlib
import json
import re

from psycopg2.errors import LockNotAvailable, SerializationFailure
from odoo import api, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import html_sanitize

_METADATA = ('name', 'subtitle', 'blog_id', 'is_published', 'website_url',
             'seo_name', 'cover_properties', 'author_id', 'tag_ids', 'published_date',
             'active', 'website_id', 'teaser_manual', 'website_meta_title',
             'website_meta_description', 'website_meta_keywords', 'website_meta_og_img')
_MAX_BYTES = 65536


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


class BlogPost(models.Model):
    _inherit = 'blog.post'

    def _editorial_cas_record(self, ident):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Editorial access denied.'))
        if self.env.context.get('lang') not in (None, False, 'en_US'):
            raise UserError(_('Only source-language editorial changes are supported.'))
        self = self.with_context({}, lang='en_US', allowed_company_ids=self.env.companies.ids)
        self.check_access_rights('read')
        self.check_access_rights('write')
        self.check_field_access_rights('read', ['content', 'write_date', *_METADATA])
        self.check_field_access_rights('write', ['content'])
        if type(ident) is not int or not 0 < ident <= 2147483647:
            raise UserError(_('Invalid editorial request.'))
        row = self.browse(ident).exists()
        if not row:
            raise UserError(_('Editorial record unavailable.'))
        row.check_access_rule('read')
        row.check_access_rule('write')
        return row

    def _editorial_cas_state(self):
        self.ensure_one()
        self.flush_recordset()
        self.invalidate_recordset()
        self.check_access_rights('read')
        self.check_access_rights('write')
        self.check_field_access_rights('read', ['content', 'write_date', *_METADATA])
        self.check_field_access_rights('write', ['content'])
        self.check_access_rule('read')
        self.check_access_rule('write')
        # read() serializes relational and date fields in RPC-compatible form.
        metadata = self.read(list(_METADATA))[0]
        metadata['tag_ids'] = sorted(metadata['tag_ids'])
        # Odoo 16 stores translations in JSONB. Inspect all stored values;
        # the source-only snapshot separately rejects translated records.
        self.env.cr.execute(
            'SELECT content, to_jsonb(blog_post), write_date FROM blog_post WHERE id=%s',
            [self.id])
        result = self.env.cr.fetchone()
        if not result:
            raise UserError(_('Editorial record unavailable.'))
        stored, raw, stamp = result
        if (not isinstance(stored, dict) or 'en_US' not in stored
                or not all(isinstance(v, str) for v in stored.values())):
            raise UserError(_('Translated or unavailable content is unsupported.'))
        metadata['stored'] = {k: raw[k] for k in _METADATA if k in raw}
        if stored['en_US'] != self.content:
            raise UserError(_('Editorial source content mismatch.'))
        if metadata['is_published'] is not False:
            raise UserError(_('Editorial record must be unpublished.'))
        revision = {'post_id': self.id,
                'write_date': stamp.isoformat(sep=' ', timespec='microseconds'),
                'content_sha256': _digest(self.content or ''),
                'metadata_sha256': _digest(json.dumps(metadata, sort_keys=True,
                                                      ensure_ascii=False))}
        return revision, stored

    def _editorial_cas_snapshot(self):
        revision, stored = self._editorial_cas_state()
        if set(stored) != {'en_US'}:
            raise UserError(_('Translated or unavailable content is unsupported.'))
        return revision


    @api.model
    def editorial_cas_revision(self, post_id):
        return self._editorial_cas_record(post_id)._editorial_cas_snapshot()

    @api.model
    def editorial_content_cas(self, request):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Editorial access denied.'))
        if type(request) is not dict or set(request) != {'post_id', 'write_date',
                'content_sha256', 'metadata_sha256', 'new_content'}:
            raise UserError(_('Invalid editorial request.'))
        html = request['new_content']
        if type(html) is not str or not html.strip() or len(html) > _MAX_BYTES:
            raise UserError(_('Invalid editorial content.'))
        try:
            if len(html.encode('utf-8')) > _MAX_BYTES:
                raise ValueError
        except (ValueError, UnicodeError):
            raise UserError(_('Invalid editorial content.')) from None
        for k in ('content_sha256', 'metadata_sha256'):
            if type(request[k]) is not str or not re.fullmatch('[0-9a-f]{64}', request[k]):
                raise UserError(_('Invalid editorial revision.'))
        if type(request['write_date']) is not str or not re.fullmatch(
                r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6}', request['write_date']):
            raise UserError(_('Invalid editorial revision.'))
        # website_blog.content disables field sanitization in Odoo 16.
        # Invoke the sanitizer independently of the caller's privilege.
        try:
            clean = html_sanitize(html, silent=False, sanitize_tags=True,
                                  sanitize_attributes=True, sanitize_form=True,
                                  strip_style=True)
        except Exception:
            raise UserError(_('Invalid editorial HTML.')) from None
        if str(clean) != html:
            raise UserError(_('Editorial HTML is not canonical safe HTML.'))
        row = self._editorial_cas_record(request['post_id'])
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute('SELECT id FROM blog_post WHERE id = %s FOR UPDATE NOWAIT', [row.id])
                if not self.env.cr.fetchone():
                    raise UserError(_('Editorial record unavailable.'))
                before = row._editorial_cas_snapshot()
                if any(before[k] != request[k] for k in before):
                    raise UserError(_('Stale editorial revision.'))
                # Exact readback remains mandatory even after sanitization.
                if not row.write({'content': html}):
                    raise UserError(_('Editorial write rejected.'))
                row.flush_recordset()
                after = row._editorial_cas_snapshot()
                if (after['metadata_sha256'] != before['metadata_sha256'] or
                        after['content_sha256'] != _digest(html)):
                    raise UserError(_('Editorial readback mismatch.'))
                return after
        except (LockNotAvailable, SerializationFailure):
            raise UserError(_('Concurrent editorial revision.')) from None
