"""Draft-only optimistic content editing with transactional readback."""
import hashlib
import json
import re

from psycopg2.errors import LockNotAvailable, SerializationFailure
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

_METADATA = ('name', 'subtitle', 'blog_id', 'is_published', 'website_url',
             'seo_name', 'cover_properties', 'author_id', 'tag_ids', 'published_date')
_MAX_BYTES = 65536


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


class BlogPost(models.Model):
    _inherit = 'blog.post'

    def _editorial_cas_record(self, ident):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Editorial access denied.'))
        self.check_access_rights('read')
        self.check_access_rights('write')
        if type(ident) is not int or not 0 < ident <= 2147483647:
            raise UserError(_('Invalid editorial request.'))
        row = self.browse(ident).exists()
        if not row:
            raise UserError(_('Editorial record unavailable.'))
        row.check_access_rule('read')
        row.check_access_rule('write')
        return row

    def _editorial_cas_snapshot(self):
        self.ensure_one()
        self.invalidate_recordset()
        self.check_access_rule('read')
        self.check_access_rule('write')
        # read() serializes relational and date fields in RPC-compatible form.
        metadata = self.read(list(_METADATA))[0]
        if metadata['is_published'] is not False:
            raise UserError(_('Editorial record must be unpublished.'))
        return {'post_id': self.id,
                'write_date': fields.Datetime.to_string(self.write_date),
                'content_sha256': _digest(self.content or ''),
                'metadata_sha256': _digest(json.dumps(metadata, sort_keys=True,
                                                      ensure_ascii=False))}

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
                r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', request['write_date']):
            raise UserError(_('Invalid editorial revision.'))
        row = self._editorial_cas_record(request['post_id'])
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute('SELECT id FROM blog_post WHERE id = %s FOR UPDATE NOWAIT', [row.id])
                if not self.env.cr.fetchone():
                    raise UserError(_('Editorial record unavailable.'))
                before = row._editorial_cas_snapshot()
                if any(before[k] != request[k] for k in before):
                    raise UserError(_('Stale editorial revision.'))
                # Let native ORM HTML sanitization run. Any transformation fails
                # closed and the savepoint rolls back the attempted write.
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
