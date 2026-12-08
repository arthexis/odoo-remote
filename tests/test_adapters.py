import json
import unittest
from unittest.mock import Mock
from odoo_https.adapters import permission_probe, mcp_reader, ToolFailure
from odoo_https.client import Client, TransportError


class Adapters(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.allowlist = {('example.record', 'check_access_rights'), ('example.record', 'search_read')}
        self.credentials = Mock(return_value=('synthetic', 'only-for-tests'))

    def test_permission_contract(self):
        self.client.call.side_effect = [True, False, TransportError('opaque')]
        self.assertEqual(permission_probe(self.client, self.credentials, ['example.record']), {
            'read_only': True, 'rights': {'example.record': {'read': True, 'create': False, 'write': None}}})
        self.assertEqual(self.credentials.call_count, 3)
        for c in self.client.call.call_args_list:
            self.assertEqual(c.args[3], 'check_access_rights')
            self.assertEqual(c.args[-1], {'raise_exception': False})

    def test_denied_probe_before_authentication(self):
        with self.assertRaises(TransportError):
            permission_probe(self.client, self.credentials, ['forbidden'])
        self.credentials.assert_not_called()
        actual = Client('https://example.invalid', 'synthetic', [('example.record', 'check_access_rights')])
        actual._rpc = Mock()
        for args, kwargs in [(['write'], {}), (['arbitrary'], {'raise_exception': False}),
                             (['read'], {'raise_exception': True})]:
            with self.assertRaises(TransportError):
                actual.call('u', 'p', 'example.record', 'check_access_rights', args, kwargs)
        actual._rpc.assert_not_called()

    def test_mcp_read_result_and_limit(self):
        self.client.call.return_value = [{'id': 42, 'name': 'Synthetic'}]
        read = mcp_reader(self.client, self.credentials, inactive_models=['example.record'])
        result = read('example.record', [], ['id'], 1, offset=2, order='id')
        self.assertEqual(json.loads(result['content'][0]['text']), self.client.call.return_value)
        self.assertEqual(self.client.call.call_args.args[-1]['context'], {'active_test': False})
        with self.assertRaises(ToolFailure) as exc:
            mcp_reader(self.client, self.credentials, max_message=1)('example.record', [], ['id'], 1)
        self.assertEqual(exc.exception.code, 'odoo_response_too_large_reduce_limit')

    def test_mcp_error_redaction(self):
        self.client.call.side_effect = TransportError('private synthetic fault', 'access_denied')
        with self.assertRaises(ToolFailure) as exc:
            mcp_reader(self.client, self.credentials)('example.record', [], ['id'], 1)
        self.assertEqual(str(exc.exception), 'odoo_access_denied')

    def test_existing_consumer_error_type(self):
        class ExistingFailure(Exception):
            pass
        self.client.call.side_effect = TransportError('opaque', 'authentication_failed')
        reader = mcp_reader(self.client, self.credentials, error_factory=ExistingFailure)
        with self.assertRaisesRegex(ExistingFailure, '^odoo_authentication_failed$'):
            reader('example.record', [], ['id'], 1)

    def test_connection_probe(self):
        client = Client('https://example.invalid', 'synthetic', [('example.record', 'read')])
        client._rpc = Mock(side_effect=[{'server_version': '16.0'}, 7])
        self.assertTrue(client.check('u', 'p'))
        self.assertEqual(client._rpc.call_args_list[0].args, ('common', 'version', ()))

if __name__ == '__main__':
    unittest.main()
