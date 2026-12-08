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
