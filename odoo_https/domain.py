"""Reusable domain-query adapter. Credentials and policy belong to the caller."""
import argparse
import json
import sys
from .client import Client, TransportError

MAX_CONFIG = 1024 * 1024


def parse_domain(source):
    value = json.loads(source)
    if not isinstance(value, list):
        raise ValueError('Domain must be a JSON array')
    return value


def parse_fields(source):
    fields = [field.strip() for field in source.split(',') if field.strip()]
    if not fields or any(not field.replace('_', '').isalnum() for field in fields):
        raise ValueError('Invalid fields')
    return fields


def search_read(client, credentials, model, domain, fields, limit=20, offset=0,
                order=None, *, inactive_models=()):
    """Preserve the native domain/read contract; no tenant-specific defaults."""
    if not isinstance(model, str) or (model, 'search_read') not in client.allowlist:
        raise TransportError('Request denied', 'access_denied')
    if (not isinstance(domain, list) or not isinstance(fields, list) or not fields
            or any(not isinstance(f, str) or not f.replace('_', '').isalnum() for f in fields)
            or type(limit) is not int or not 1 <= limit <= 200
            or type(offset) is not int or offset < 0
            or (order is not None and not isinstance(order, str))):
        raise ValueError('Invalid domain query')
    options = dict(fields=fields, limit=limit, offset=offset)
    if order:
        options['order'] = order
    if model in inactive_models:
        options['context'] = {'active_test': False}
    username, password = credentials(model)
    result = client.call(username, password, model, 'search_read', [domain], options)
    if not isinstance(result, list) or any(not isinstance(record, dict) for record in result):
        raise TransportError('Unexpected query response', 'invalid_response')
    return result


def main(argv=None):
    """Read trusted transport configuration from stdin, nonsecret query flags from argv."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--model')
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--rights', '--crm-check', dest='rights', action='store_true')
    parser.add_argument('--domain', default='[]')
    parser.add_argument('--fields', default='id')
    parser.add_argument('--limit', type=int, default=20)
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--order')
    parser.add_argument('--include-inactive', action='store_true')
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 200 or args.offset < 0:
        parser.error('--limit must be 1-200 and --offset must be non-negative')
    try:
        raw = sys.stdin.buffer.read(MAX_CONFIG + 1)
        if len(raw) > MAX_CONFIG:
            raise ValueError('Configuration too large')
        cfg = json.loads(raw)
        inactive = cfg.get('inactive_models', [])
        if not isinstance(inactive, list) or any(not isinstance(m, str) for m in inactive):
            raise ValueError('Invalid inactive-model policy')
        if args.include_inactive and args.model not in inactive:
            raise TransportError('Request denied', 'access_denied')
        client = Client(cfg['url'], cfg['database'], cfg['allowlist'], cfg.get('timeout', 10))
        if args.check:
            client.check(cfg['username'], cfg['password'])
            print('HTTPS XML-RPC authentication is available.')
            return 0
        if args.rights:
            from .adapters import permission_probe
            result = permission_probe(client, lambda model: (cfg['username'], cfg['password']),
                                      cfg['probe_models'])
            print(json.dumps(result, indent=2))
            return 0
        result = search_read(client, lambda model: (cfg['username'], cfg['password']),
                             args.model, parse_domain(args.domain), parse_fields(args.fields),
                             args.limit, args.offset, args.order, inactive_models=inactive)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str, allow_nan=False))
        return 0
    except TransportError as exc:
        safe = {'model_unavailable', 'access_denied', 'credential_unavailable',
                'authentication_failed', 'transport_unavailable', 'invalid_response', 'response_too_large'}
        print('odoo-domain: ' + (exc.code if exc.code in safe else 'transport_unavailable'), file=sys.stderr)
        return 1
    except Exception:
        print('Request failed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
