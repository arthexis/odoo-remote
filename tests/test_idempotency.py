import unittest
from decimal import Decimal
from odoo_https.idempotency import advisory_lock_key, payload_digest, request_identity

REQUEST = '12345678-1234-4234-8234-123456789abc'


class IdentityContract(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(request_identity('example.create', 7, REQUEST),
                         ('example.create', 7, REQUEST))
        a = advisory_lock_key('example.create', 7, REQUEST)
        self.assertEqual(a, advisory_lock_key('example.create', 7, REQUEST))
        self.assertTrue(-(2**63) <= a < 2**63)
        self.assertNotEqual(a, advisory_lock_key('example.create', 8, REQUEST))
        self.assertNotEqual(a, advisory_lock_key('example.update', 7, REQUEST))
        self.assertNotEqual(a, advisory_lock_key('example.create', 7, REQUEST[:-1]+'d'))

    def test_invalid_identity(self):
        for args in [('bad scope', 7, REQUEST), ('x'*97, 7, REQUEST),
                     ('example.create', True, REQUEST), ('example.create', 0, REQUEST),
                     ('example.create', 2**31, REQUEST),
                     ('example.create', 7, REQUEST.upper()),
                     ('example.create', 7, '00000000-0000-0000-0000-000000000000')]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                request_identity(*args)

    def test_canonical_and_type_preserving(self):
        a = {'b': [1, False, None], 'a': {'z': 'é', 'y': '1.00'}}
        b = {'a': {'y':'1.00', 'z':'é'}, 'b':[1,False,None]}
        self.assertEqual(payload_digest(a), payload_digest(b))
        self.assertEqual(len({payload_digest({'v':v}) for v in
                             [1, True, '1', None, [1], {'a':1}]}),6)
        self.assertNotEqual(payload_digest({'v':[1,2]}),payload_digest({'v':[2,1]}))
        self.assertNotEqual(payload_digest({'v':'é'}),payload_digest({'v':'e\u0301'}))

    def test_invalid_or_unbounded(self):
        cycle = []
        cycle.append(cycle)
        deep = 0
        for _ in range(14):
            deep = [deep]
        for obj in [[], {'v':float('nan')}, {'v':1.0}, {'v':Decimal('1')},
                    {'v':2**53}, {1:'a'}, {'v':(1,)}, {'v':chr(0xd800)},
                    {'v':'x'*65536}, {'v':['x'*32768]*3},
                    {'v':'é'*12000}, {'v':list(range(4096))},
                    {'v':cycle}, {'v':deep}]:
            with self.assertRaises(ValueError):
                payload_digest(obj)

    def test_versioned_vectors(self):
        import hashlib
        self.assertEqual(payload_digest({'a':1}),hashlib.sha256(
            b'odoo-remote/payload/v1\x00{"a":1}').hexdigest())
        data = b'odoo-remote/receipt-lock/v1\x00["example.create",7,"12345678-1234-4234-8234-123456789abc"]'
        self.assertEqual(advisory_lock_key('example.create',7,REQUEST),
                         int.from_bytes(hashlib.sha256(data).digest()[:8],'big',signed=True))
