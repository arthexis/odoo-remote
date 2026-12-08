import unittest
from unittest.mock import Mock
from odoo_https.domain import parse_domain, parse_fields, search_read
from odoo_https.client import TransportError


class DomainContract(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.allowlist = {('example.record', 'search_read')}
        self.client.call.return_value = [{'id': 42, 'name': 'Synthetic'}]
        self.credentials = Mock(return_value=('synthetic', 'test-only'))

    def test_native_pagination_and_context(self):
        domain = parse_domain('[["active", "=", false]]')
        fields = parse_fields('id, name')
        result = search_read(self.client, self.credentials, 'example.record', domain,
                             fields, 20, 5, 'id desc', inactive_models=['example.record'])
        self.assertEqual(result, self.client.call.return_value)
        self.credentials.assert_called_once_with('example.record')
        self.client.call.assert_called_once_with('synthetic', 'test-only', 'example.record',
            'search_read', [domain], dict(fields=fields, limit=20, offset=5,
                                         order='id desc', context={'active_test': False}))

    def test_disallowed_model_does_not_get_credentials(self):
        with self.assertRaises(TransportError):
            search_read(self.client, self.credentials, 'forbidden', [], ['id'])
        self.credentials.assert_not_called()
        self.client.call.assert_not_called()

    def test_invalid_query_does_not_get_credentials(self):
        for limit, offset in [(0, 0), (201, 0), (True, 0), (1, -1)]:
            with self.assertRaises(ValueError):
                search_read(self.client, self.credentials, 'example.record', [], ['id'], limit, offset)
        self.credentials.assert_not_called()
        for raw in ('{}', 'null'):
            with self.assertRaises(ValueError): parse_domain(raw)
        with self.assertRaises(ValueError): parse_fields('id;name')

    def test_no_context_by_default_and_invalid_response(self):
        self.client.call.return_value = {'unexpected': True}
        with self.assertRaises(TransportError):
            search_read(self.client, self.credentials, 'example.record', [], ['id'])
        self.assertEqual(self.client.call.call_args.args[-1], {'fields':['id'], 'limit':20, 'offset':0})
