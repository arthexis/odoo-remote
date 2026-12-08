# CRM Lifecycle for Odoo 16

The addon archives old paid opportunities without treating them as lost.
Set `crm_lifecycle.paid_stage_id` to a global, folded, won stage. Missing or
invalid stage configuration disables the job. Set `crm_lifecycle.retention_days`
and `crm_lifecycle.batch_size` to positive integers (maximum 100000); absent
values default to 30 and 100. Invalid values disable the job. Opportunities
with pending activities are excluded and each candidate is locked and checked
again before archive. Restoration clears the marker and preserves won status;
normal loss handling remains native.

The daily scheduled action is installed inactive. An administrator controls its
interval and activation through Odoo's scheduled actions. Test configuration
and backups before enabling it. This module does not infer payment from invoices.

## Compatibility and licensing

Licensed under MIT; see the repository LICENSE. On Odoo 16 the manifest
uses the supported Other OSI approved licence value. Do not install alongside
another addon overriding the same lifecycle without validating an offline
migration and rollback. Site-specific upgrade mappings belong in the
installation's private configuration and operating documentation.

## Migration acceptance gate

`tools/migration_preflight.py` is an offline inventory planning primitive,
not an installer or database migration. It requires explicitly supplied legacy
and destination names, checks for missing items and collisions, and records the
cron and record-count inventory. Repeated planning does not modify inventory.
Rollback requires a verified offline database and addon backup. A real rename
must additionally preserve ORM metadata, references, field values, access rules,
configuration, external IDs and cron state atomically, and must be exercised
against a disposable legacy Odoo database including failure and restore. The narrow offline rename and installed synthetic addon fixture below cover this supported case; arbitrary third-party extensions require separate acceptance.

Activity admission and reassignment use the same lead row lock as archival.
A no-op row-version update makes stale PostgreSQL repeatable-read snapshots
conflict instead of silently missing a newly committed activity. Restore a paid
archived lead before admitting a new activity. Hosted acceptance exercises
independent transactions; direct SQL that bypasses ORM is outside this contract.

The narrow offline SQL rename primitive in tools/legacy_rename.py has an
explicit mapping and uses transactional DDL and metadata updates. Its caller
owns commit/rollback. It is not a general Odoo upgrade tool: the hosted
synthetic PostgreSQL schema test covers data preservation, collisions and
transaction rollback, but a legacy addon registry upgrade and backup restore
must be verified by the hosted installed-addon acceptance harness. Production migrations additionally require site-specific review, a verified offline backup and maintenance approval.
