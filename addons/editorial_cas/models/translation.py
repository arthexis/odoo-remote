"""Explicit existing-language, term-only compare-and-set."""
import json
import re
from psycopg2.errors import LockNotAvailable, SerializationFailure
from odoo import api, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import html_sanitize
from .blog_post import _digest, _MAX_BYTES


def _safe_html(value):
    if type(value) is not str or not value.strip() or len(value) > _MAX_BYTES:
        raise UserError(_('Invalid translation HTML.'))
    try:
        if len(value.encode('utf-8')) > _MAX_BYTES:
            raise ValueError
        clean = html_sanitize(value, silent=False, sanitize_tags=True,
                              sanitize_attributes=True, sanitize_form=True,
                              strip_style=True)
    except Exception:
        raise UserError(_('Invalid translation HTML.')) from None
    if str(clean) != value:
        raise UserError(_('Translation HTML is not canonical safe HTML.'))


class BlogPost(models.Model):
    _inherit = 'blog.post'

    def _editorial_translation_snapshot(self, language):
        # Bound the stored map before materializing it into Python.
        self.flush_recordset(['content'])
        self.env.cr.execute(
            'SELECT octet_length(content::text) FROM blog_post WHERE id=%s',
            [self.id])
        size = self.env.cr.fetchone()
        if not size or size[0] is None or size[0] > 1048576:
            raise UserError(_('Translation map exceeds resource bounds.'))
        rev, stored = self._editorial_cas_state()
        if len(stored) > 32 or any(len(v.encode('utf-8')) > _MAX_BYTES
                                  for v in stored.values()):
            raise UserError(_('Translation map exceeds resource bounds.'))
        if (type(language) is not str or language == 'en_US'
                or language not in stored
                or language not in dict(self.env['res.lang'].get_installed())):
            raise UserError(_('Existing active target translation required.'))
        rev['language'] = language
        rev['translations_sha256'] = _digest(json.dumps(
            stored, sort_keys=True, ensure_ascii=False))
        return rev, stored

    @api.model
    def editorial_translation_revision(self, post_id, language):
        row = self._editorial_cas_record(post_id)
        return row._editorial_translation_snapshot(language)[0]

    @api.model
    def editorial_translation_cas(self, request):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Editorial access denied.'))
        keys = {'post_id','language','write_date','content_sha256',
                'metadata_sha256','translations_sha256','old_term',
                'new_term','expected_html'}
        if type(request) is not dict or set(request) != keys:
            raise UserError(_('Invalid translation request.'))
        for key in ('content_sha256', 'metadata_sha256', 'translations_sha256'):
            if type(request[key]) is not str or not re.fullmatch('[0-9a-f]{64}', request[key]):
                raise UserError(_('Invalid translation revision.'))
        if type(request['write_date']) is not str or not re.fullmatch(
                r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6}', request['write_date']):
            raise UserError(_('Invalid translation revision.'))
        old, new = request['old_term'], request['new_term']
        for value in (old, new):
            if (type(value) is not str or not value.strip() or len(value)>4096
                    or any(c in value for c in '<>&') or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in value)):
                raise UserError(_('Only bounded plain-text terms are supported.'))
        if old == new:
            raise UserError(_('Translation must change.'))
        _safe_html(request['expected_html'])
        row = self._editorial_cas_record(request['post_id'])
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute('SELECT id FROM blog_post WHERE id=%s FOR UPDATE NOWAIT', [row.id])
                if not self.env.cr.fetchone():
                    raise UserError(_('Editorial record unavailable.'))
                before, stored = row._editorial_translation_snapshot(request['language'])
                if any(before[k] != request[k] for k in before):
                    raise UserError(_('Stale translation revision.'))
                lang = before['language']
                field = row._fields['content']
                if list(field.get_trans_terms(stored[lang])).count(old) != 1:
                    raise UserError(_('Missing or ambiguous translation term.'))
                expected = dict(stored)
                expected[lang] = field.translate({old:new}.get, stored[lang])
                if expected[lang] != request['expected_html'] or expected[lang] == stored[lang]:
                    raise UserError(_('Unexpected translation result.'))
                _safe_html(expected[lang])
                if not row.update_field_translations('content', {lang:{old:new}}):
                    raise UserError(_('Translation update rejected.'))
                after, actual = row._editorial_translation_snapshot(lang)
                if actual != expected or after['metadata_sha256'] != before['metadata_sha256']:
                    raise UserError(_('Translation readback mismatch.'))
                return after
        except (LockNotAvailable, SerializationFailure):
            raise UserError(_('Concurrent editorial revision.')) from None
