# Odoo Remote

## HTTPS read client

`python -m odoo_https` reads one JSON object from standard input and writes the
result as JSON. It requires `url` (an HTTPS origin), `database`, `username`,
`password`, `model`, `method`, and `allowlist` (an array of `[model, method]`
pairs). Optional `args`, `kwargs`, and `timeout` are passed to the read call.
Provide input through a private local channel, not command-line arguments.
Output may contain sensitive records; callers must protect it.

Each call authenticates separately. The client limits methods to `read`,
`search`, `search_read`, `search_count`, and `fields_get` as well as the
explicit allowlist. It validates TLS using the system trust store, does not
follow redirects, caps response bytes at 2 MiB, and applies a socket timeout of
at most 60 seconds. The timeout is per socket operation, not a total deadline.
Errors returned to the caller contain no server response or credentials.
The caller is responsible for restricting model access and requested fields,
and for protecting stdin, stdout, and server-side access.

Run the synthetic tests with `python3 -m unittest discover -s tests -v`.

### Domain CLI and MCP compatibility

Run `python -m odoo_https.domain --model MODEL --domain '[]' --fields id --limit 20`
with trusted JSON transport configuration on stdin. The same configuration supports
`--check` for version/authentication and `--rights` (alias `--crm-check`) for
read-only permission probes using an explicit `probe_models` list and allowlist.
`check_access_rights` only checks permissions; it never executes those operations.

Use `odoo_https.adapters.mcp_reader` to create a read callback with the existing
content envelope, stable error codes, per-call credential callback, and optional
consumer-specific error factory. Model/field policy, credential acquisition and
all mutation tools remain in the caller. Use dedicated least-privilege accounts.

## CRM Lifecycle

See [the addon documentation](addons/crm_lifecycle/README.md) for supported
Odoo 16 lifecycle policy, offline migration scope and backup/restore acceptance.

## Catalog discovery (read only)

`odoo_https.catalog.CatalogReader(client, credentials)` inspects product type
metadata, categories and units using explicitly allowlisted methods. It uses
bounded ID-keyset pagination and fails rather than silently truncating a result.
`find_sku(sku)` looks up an exact visible, active template SKU and rejects
ambiguous matches. Results obey the caller's Odoo access rules and are not a
transactional catalog snapshot or a guarantee of uniqueness across hidden or
inactive records. No product, price or quotation mutation is implemented here.

### Offline quotation price planning

The MIT-licensed `odoo_https.pricing` module validates caller-supplied
CSV manifests and reconciles Decimal unit prices against both aggregate
and per-line HALF_UP totals. The planner accepts decimal-place quanta,
uses at most four ticks per line, and fails closed on search exhaustion.
It neither opens an Odoo session nor creates a product or quotation.
The caller retains currency/tax policy and must verify persisted prices.

The planner stores exact integer extension states, uses compact base-nine
paths, and eliminates unreachable states with suffix bounds. Its frontier
is capped at 2,000 states, with at most 300,000 candidate transitions.
Pruning and budget exhaustion may reject feasible plans; no approximate
price is returned. The independent small-case oracle checks optimality
before pruning. Run the Linux resource acceptance with
`python3 -S tools/benchmark_pricing.py` (128 MiB address space and seven
seconds per isolated process). This is not a production latency guarantee.

## Offline quotation line planning

`odoo_https.quotation` builds a deterministic, immutable plan from explicit
variant, unit, tax IDs, quantities, stored unit prices and section headings.
It produces Odoo command values only; it never connects to Odoo or writes.
Prices must already conform to the caller-specified decimal precision.
Supported semantics are tax-exclusive prices, no discounts, per-line
HALF_UP currency rounding and independently supplied expected line taxes.
The verifier checks the complete ordered header/line snapshot, including
exact tax sets, repeated variants, section positions, quantities, prices,
and totals. Missing or malformed data is unavailable, not verified.
Only bounded IEEE-754 noise at the currency boundary is tolerated.
The caller is responsible for snapshot consistency, authorization,
tax policy, and all writes. No retries or persistence guarantees.

### Request identity primitives

The offline idempotency module validates a canonical non-nil UUID and a
server-owned operation and principal scope, hashes a bounded canonical
JSON object, and derives a signed PostgreSQL advisory lock key. Versioned
hash domains are stable protocol identifiers. Floats, non-string object
keys, invalid Unicode, excessive nesting and oversized payloads are rejected.
Business normalization (including monetary values as canonical strings)
belongs to the caller.

This is not an exactly-once executor or a durable receipt store. A server
must enforce the full unique operation/principal/request identity, bind the
digest to the normalized authorized payload, atomically commit creation
and receipt, and recheck access to the target on replay/status. Advisory
lock collisions are not identity collisions. In PostgreSQL repeatable-read
transactions an earlier snapshot may not see a concurrent receipt after
lock acquisition; a uniqueness conflict must roll back the operation and
reconciliation must use a fresh transaction. No automatic mutation retries.
