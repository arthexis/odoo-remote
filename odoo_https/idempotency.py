"""Offline request identity primitives; not an exactly-once executor."""
import hashlib
import json
import re
import uuid

MAX_BYTES = 65536
MAX_DEPTH = 12
MAX_NODES = 4096
MAX_INT = 2**53 - 1
_OPERATION = re.compile(r'[a-z][a-z0-9_.-]{0,95}', re.ASCII)


def request_identity(operation, principal, request_id):
    """Validate an explicit server-owned operation and principal scope."""
    if (type(operation) is not str or not _OPERATION.fullmatch(operation)
            or type(principal) is not int or not 0 < principal <= 2147483647
            or type(request_id) is not str or len(request_id) != 36):
        raise ValueError('Invalid request identity')
    try:
        if str(uuid.UUID(request_id)) != request_id or request_id == str(uuid.UUID(int=0)):
            raise ValueError
    except ValueError:
        raise ValueError('Invalid request identity') from None
    return operation, principal, request_id


def _encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def payload_digest(payload):
    """Hash bounded JSON primitives, preserving types and list order.

    Callers normalize business values first. Decimal values must be
    supplied as explicit canonical strings; floats are not admitted.
    """
    if type(payload) is not dict:
        raise ValueError('Payload must be an object')
    nodes = 0
    string_bytes = 0

    def walk(value, depth):
        nonlocal nodes, string_bytes
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError('Payload exceeds resource bounds')
        kind = type(value)
        if kind is str:
            if len(value) > MAX_BYTES:
                raise ValueError('Payload exceeds resource bounds')
            try:
                string_bytes += len(value.encode('utf-8'))
            except UnicodeError:
                raise ValueError('Invalid payload string') from None
            if string_bytes > MAX_BYTES:
                raise ValueError('Payload exceeds resource bounds')
        elif kind is int:
            if not -MAX_INT <= value <= MAX_INT:
                raise ValueError('Payload integer exceeds bounds')
        elif kind in (bool, type(None)):
            pass
        elif kind is list:
            if len(value) > MAX_NODES:
                raise ValueError('Payload exceeds resource bounds')
            for item in value:
                walk(item, depth+1)
        elif kind is dict:
            if len(value) > MAX_NODES:
                raise ValueError('Payload exceeds resource bounds')
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError('Payload keys must be strings')
                walk(key, depth+1)
                walk(item, depth+1)
        else:
            raise ValueError('Unsupported payload value')

    walk(payload, 0)
    data = _encode(payload)
    if len(data) > MAX_BYTES:
        raise ValueError('Payload exceeds resource bounds')
    return hashlib.sha256(b'odoo-remote/payload/v1\x00' + data).hexdigest()


def advisory_lock_key(operation, principal, request_id):
    """Signed bigint for a PostgreSQL advisory transaction lock.

    Collisions serialize unrelated requests; the full identity, not the
    truncated lock key, must be the unique receipt key.
    """
    identity = request_identity(operation, principal, request_id)
    digest = hashlib.sha256(b'odoo-remote/receipt-lock/v1\x00' + _encode(identity)).digest()
    return int.from_bytes(digest[:8], 'big', signed=True)
