# Draft Quotation Editing

MIT, Odoo 16. One operation per call to the ordinary sale.order record
method `quotation_draft_edit(expected_name, expected_partner_id, change)`.
Update a line with its id and any of quantity, price_unit, name. Create
with product_id and quantity, optionally price_unit and name. Odoo computes
the omitted defaults, tax mapping, discounts and totals. All writes use
ordinary ORM commands with the current user's access rights. A native
PostgreSQL row lock protects the draft-state check against changes to the
order, and a savepoint rolls back a failed final verification. Verification
uses Odoo's quantity/price precision; omitted fields may recompute naturally.

Not a global restriction on other Odoo editing methods, and not a receipt
or duplicate-prevention system: repeated products are legitimate. After
an uncertain creation response inspect the order before submitting again.
No confirmation, sending, deletion, explicit tax overrides or commercial
policies. No additional tables or permissions. Installation is separate.
