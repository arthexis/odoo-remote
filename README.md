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
