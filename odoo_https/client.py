"""Minimal read-only XML-RPC client with no stored credentials."""
import http.client
import math
import ssl
import xmlrpc.client
from urllib.parse import urlsplit

READ_METHODS = frozenset({'read', 'search', 'search_read', 'search_count', 'fields_get'})
PROBE_METHOD = 'check_access_rights'
PROBE_OPERATIONS = frozenset({'read', 'create', 'write', 'unlink'})
MAX_RESPONSE = 2 * 1024 * 1024


class TransportError(Exception):
    """An operation failed; details are deliberately withheld."""
    def __init__(self, message, code="transport_unavailable"):
        super().__init__(message)
        self.code = code


class Client:
    def __init__(self, url, database, allowlist, timeout=10):
        try:
            parts = urlsplit(url)
            port = parts.port
            if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
                    or parts.password is not None or parts.path not in ('', '/')
                    or parts.query or parts.fragment
                    or not isinstance(database, str) or not database
                    or port == 0
                    or not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                    or not math.isfinite(timeout) or not 0 < timeout <= 60):
                raise ValueError
            if not isinstance(allowlist, (list, tuple)) or any(
                    not isinstance(pair, (list, tuple)) or len(pair) != 2
                    for pair in allowlist):
                raise ValueError
            pairs = frozenset(tuple(pair) for pair in allowlist)
            if not pairs or any(len(p) != 2 or not isinstance(p[0], str) or not p[0]
                                or p[1] not in READ_METHODS | {PROBE_METHOD} for p in pairs):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('Invalid transport configuration') from None
        self.host, self.port = parts.hostname, port or 443
        self.database, self.allowlist, self.timeout = database, pairs, timeout

    def _rpc(self, endpoint, method, args):
        connection = None
        try:
            payload = xmlrpc.client.dumps(args, methodname=method, allow_none=True).encode('utf-8')
            connection = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout,
                                                    context=ssl.create_default_context())
            connection.request('POST', '/xmlrpc/2/' + endpoint, body=payload,
                               headers={'Content-Type': 'text/xml'})
            response = connection.getresponse()
            if response.status != 200:
                raise TransportError('Request failed')
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise TransportError('Request failed', 'response_too_large')
            values, _ = xmlrpc.client.loads(body)
            if len(values) != 1:
                raise TransportError('Request failed')
            return values[0]
        except TransportError:
            raise
        except xmlrpc.client.Fault as exc:
            fault = exc.faultString if isinstance(exc.faultString, str) else ""
            # Odoo /xmlrpc/2 sends numeric faults for AccessDenied and AccessError.
            code = ('access_denied' if exc.faultCode in (3, 4)
                    or 'AccessError' in fault or 'AccessDenied' in fault
                    else 'model_unavailable' if 'KeyError:' in fault or ("Object " in fault and "doesn't exist" in fault)
                    else 'transport_unavailable')
            raise TransportError('Request failed', code) from None
        except (ValueError, xmlrpc.client.ResponseError):
            raise TransportError('Request failed', 'invalid_response') from None
        except Exception:
            raise TransportError('Request failed') from None
        finally:
            if connection is not None:
                connection.close()

    def _authenticate(self, username, password):
        if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
            raise TransportError('Request denied', 'credential_unavailable')
        uid = self._rpc('common', 'authenticate', (self.database, username, password, {}))
        if isinstance(uid, bool) or not isinstance(uid, int) or uid <= 0:
            raise TransportError('Authentication failed', 'authentication_failed')
        return uid

    def check(self, username, password):
        version = self._rpc('common', 'version', ())
        if not isinstance(version, dict) or not version.get('server_version'):
            raise TransportError('Request failed', 'invalid_response')
        self._authenticate(username, password)
        return True

    def call(self, username, password, model, method, args=None, kwargs=None):
        if (not isinstance(model, str) or not isinstance(method, str)
                or (model, method) not in self.allowlist
                or (args is not None and not isinstance(args, (list, tuple)))
                or (kwargs is not None and not isinstance(kwargs, dict))):
            raise TransportError('Request denied', 'access_denied')
        if method == PROBE_METHOD and (not isinstance(args, (list, tuple)) or len(args) != 1
                or not isinstance(args[0], str) or args[0] not in PROBE_OPERATIONS
                or not isinstance(kwargs, dict) or set(kwargs) != {'raise_exception'}
                or kwargs['raise_exception'] is not False):
            raise TransportError('Request denied', 'access_denied')
        uid = self._authenticate(username, password)
        return self._rpc('object', 'execute_kw', (self.database, uid, password, model, method,
                                                   args if args is not None else [],
                                                   kwargs if kwargs is not None else {}))
