"""Read-only permission probes and MCP result compatibility, without tenant policy."""
import json
from .client import TransportError, PROBE_METHOD, PROBE_OPERATIONS
from .domain import search_read

MCP_ERRORS = {
    'model_unavailable': 'model_unavailable',
    'access_denied': 'odoo_access_denied',
    'credential_unavailable': 'odoo_credential_unavailable',
    'authentication_failed': 'odoo_authentication_failed',
    'transport_unavailable': 'odoo_transport_unavailable',
    'invalid_response': 'invalid_odoo_response',
    'response_too_large': 'odoo_response_too_large_reduce_limit',
}


class ToolFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def permission_probe(client, credentials, models, operations=('read', 'create', 'write')):
    """Return True, False, or None (indeterminate) without executing any mutation."""
    if (not isinstance(models, (tuple, list)) or not models
            or any(not isinstance(m, str) or (m, PROBE_METHOD) not in client.allowlist for m in models)
            or not isinstance(operations, (tuple, list)) or not operations
            or any(not isinstance(o, str) or o not in PROBE_OPERATIONS for o in operations)):
        raise TransportError('Request denied', 'access_denied')
    rights = {}
    for model in models:
        rights[model] = {}
        for operation in operations:
            user, password = credentials(model)
            try:
                result = client.call(user, password, model, PROBE_METHOD,
                                     [operation], {'raise_exception': False})
                rights[model][operation] = result if type(result) is bool else None
            except TransportError:
                rights[model][operation] = None
    return {'read_only': True, 'rights': rights}


def mcp_reader(client, credentials, *, inactive_models=(), max_message=2*1024*1024,
               error_factory=ToolFailure):
    """Supply the existing read-callback signature; caller owns tool schemas and policy."""
    if type(max_message) is not int or not 1 <= max_message <= 2*1024*1024:
        raise ValueError('Invalid result bound')
    def read(model, domain, fields, limit, *, offset=0, order=None):
        try:
            result = search_read(client, credentials, model, domain, fields, limit,
                                 offset, order, inactive_models=inactive_models)
            raw = json.dumps(result, ensure_ascii=False, allow_nan=False, default=str)
        except TransportError as exc:
            raise error_factory(MCP_ERRORS.get(exc.code, 'odoo_read_unavailable')) from None
        except (ValueError, TypeError):
            raise error_factory('invalid_odoo_response') from None
        except Exception:
            raise error_factory('odoo_read_unavailable') from None
        if len(raw.encode('utf-8')) > max_message:
            raise error_factory('odoo_response_too_large_reduce_limit')
        return {'content': [{'type': 'text', 'text': raw}]}
    return read
