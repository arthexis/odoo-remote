# Editorial content CAS

Draft-only server-side content compare-and-set. The system administrator
must also satisfy native read/write ACLs and record rules. Obtain a revision
with editorial_cas_revision(post_id), then pass that exact dictionary with
new_content to editorial_content_cas. The server locks the row with NOWAIT
and verifies revision and preserved metadata before writing; explicit strict HTML sanitization and exact ORM readback are required. A failed readback rolls back
the savepoint. The caller owns source approval, durable backup, receipt and
independent readback. No commit is performed by the RPC method.

MIT; the manifest uses the Odoo 16 category Other OSI approved licence.
The candidate accepts canonical safe HTML and source-language en_US only.
Records containing additional stored content translations are rejected,
including inactive-language translations. No translation rewriting is
supported; a future extension requires a separate explicit contract.
Revision stamps preserve PostgreSQL microseconds; metadata includes stored
translations of protected metadata fields. The caller receives only digests.
Initial candidate: not approved for installation. Real ORM acceptance,
including the denial and rollback paths, remains mandatory before merge.

## Multilingual extension boundary

Odoo 16 stores translated values as JSONB, with en_US as the fallback.
For callable translation fields (including blog.post.content), ordinary
ORM writes rebuild translations by matching old and new HTML terms; even
unchanged language entries cannot be assumed to survive byte-for-byte.
See upstream Odoo 16 odoo/fields.py (the translated field write method)
and odoo/models.py (update_field_translations).

The native term-update API can preserve other language values for a
term-only edit but is not an arbitrary replacement of translated HTML.
A separate multilingual CAS should bind its revision to the entire stored
language map (including inactive languages), specify the exact language
and term edit, sanitize complete resulting HTML, and verify all unchanged
language values byte-for-byte under the same row lock and savepoint.
Reject missing, ambiguous or stale terms; never infer, delete or silently
regenerate another translation. Explicit source-language structural
changes need a complete separately approved multilingual replacement
contract. Direct SQL content replacement is not a supported write path.

### Term-scoped multilingual CAS (candidate)

Use editorial_translation_revision(post_id, language) with an existing
active non-source language. Pass the returned revision plus old_term,
new_term and expected_html to editorial_translation_cas. Only unique
plain-text terms are admitted; expected_html must be the complete
canonical sanitized target document. The complete JSONB map is compared
after native term update; any collateral change rolls back. This draft
requires green ORM and cross-transaction acceptance.
Limits: 32 stored languages, 1 MiB serialized JSONB map, 64 KiB UTF-8
per document, 4096 characters per plain-text term. No malformed revision
strings or surrogate code points. These are admission bounds, not a
production latency guarantee.
No language creation, fallback edits or source structure changes.
