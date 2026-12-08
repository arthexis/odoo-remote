# Editorial content CAS

Draft-only server-side content compare-and-set. The system administrator
must also satisfy native read/write ACLs and record rules. Obtain a revision
with editorial_cas_revision(post_id), then pass that exact dictionary with
new_content to editorial_content_cas. The server locks the row with NOWAIT
and verifies revision and preserved metadata before writing; native ORM
sanitization and exact readback are required. A failed readback rolls back
the savepoint. The caller owns source approval, durable backup, receipt and
independent readback. No commit is performed by the RPC method.

Initial candidate: not approved for installation. Translation behavior,
record-rule coverage, sanitizer behavior with privileged users, and actual
Odoo 16 lock contention require acceptance before merge.
