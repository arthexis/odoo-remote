# Customer Vehicles

Conventional Odoo 16 addon, MIT. Assign Vehicle Reader or Vehicle Manager
through standard Odoo user settings. Readers can read; managers can create,
edit and archive, but not delete. Native company rules restrict visible
records and native company checks enforce compatible customers.

VINs are canonical uppercase, 17 ASCII characters excluding I, O and Q.
PostgreSQL UNIQUE(vin) prevents duplicates even for archived records.
This is a format check, not VIN authenticity verification.
No custom RPC mutations, receipt ledger, revision counter or advisory locks.
The existing private addon and its data are not migrated by this module.
Installation and data migration require separate approval.
