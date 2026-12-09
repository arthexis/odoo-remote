import unittest
import xmlrpc.client
from unittest.mock import patch
from odoo_https.client import Client, TransportError, MAX_RESPONSE


class Response:
    status = 200
    def __init__(self, body): self.body = body
    def read(self, size): return self.body[:size]


class Connection:
    instances = []
    responses = []
    def __init__(self, *args, **kwargs):
        self.requests = []
        self.closed = False
        self.instances.append(self)
    def request(self, *args, **kwargs): self.requests.append((args, kwargs))
    def getresponse(self): return self.responses.pop(0)
    def close(self): self.closed = True


def response(value):
    return Response(xmlrpc.client.dumps((value,), methodresponse=True).encode())


class TestHTTPS(unittest.TestCase):
    def setUp(self):
        Connection.instances = []
        Connection.responses = []
        self.client = Client('https://example.invalid', 'synthetic', [('res.partner', 'search_read')])

    @patch('odoo_https.client.http.client.HTTPSConnection', Connection)
    def test_request_scoped_auth_and_execution(self):
        Connection.responses = [response(7), response([{'id': 1}]), response(8), response([])]
        self.assertEqual(self.client.call('a', 'secret-a', 'res.partner', 'search_read'), [{'id': 1}])
        self.client.call('b', 'secret-b', 'res.partner', 'search_read')
        self.assertEqual(len(Connection.instances), 4)
        self.assertTrue(all(c.closed for c in Connection.instances))
        args, method = xmlrpc.client.loads(Connection.instances[1].requests[0][1]['body'])
        self.assertEqual(method, 'execute_kw')
        self.assertEqual(args[1:5], (7, 'secret-a', 'res.partner', 'search_read'))
        self.assertNotIn(b'secret-a', Connection.instances[3].requests[0][1]['body'])

    @patch('odoo_https.client.http.client.HTTPSConnection', Connection)
    def test_denied_and_auth_failure(self):
        with self.assertRaises(TransportError): self.client.call('a', 'b', 'res.partner', 'write')
        self.assertFalse(Connection.instances)
        Connection.responses = [response(False)]
        with self.assertRaises(TransportError): self.client.call('a', 'b', 'res.partner', 'search_read')
        self.assertEqual(len(Connection.instances), 1)

    @patch('odoo_https.client.http.client.HTTPSConnection', Connection)
    def test_xmlrpc_fault_classification_and_redaction(self):
        cases = (
            (3, 'Private authentication detail', 'access_denied'),
            (4, "Object 'private.model' doesn't exist or is inaccessible", 'access_denied'),
            (1, 'Private application error', 'transport_unavailable'),
            (2, 'Private warning', 'transport_unavailable'),
            (1, "KeyError: 'private.model'", 'model_unavailable'),
            (1, 'odoo.exceptions.AccessError: private detail', 'access_denied'),
        )
        for fault_code, detail, expected_code in cases:
            with self.subTest(fault_code=fault_code, expected_code=expected_code):
                fault = xmlrpc.client.Fault(fault_code, detail)
                Connection.responses = [response(7), Response(xmlrpc.client.dumps(fault).encode())]
                with self.assertRaises(TransportError) as error:
                    self.client.call('user', 'secret', 'res.partner', 'search_read')
                self.assertEqual(error.exception.code, expected_code)
                self.assertEqual(str(error.exception), 'Request failed')
                self.assertTrue(error.exception.__suppress_context__)

    @patch('odoo_https.client.http.client.HTTPSConnection', Connection)
    def test_failure_is_redacted_and_bounded(self):
        for body in (b'x' * (MAX_RESPONSE + 1), b'private invalid xml'):
            Connection.responses = [Response(body)]
            with self.assertRaises(TransportError) as error:
                self.client.call('user', 'secret', 'res.partner', 'search_read')
            self.assertEqual(str(error.exception), 'Request failed')
        redirect = Response(b'')
        redirect.status = 302
        Connection.responses = [redirect]
        with self.assertRaises(TransportError): self.client.call('u', 'p', 'res.partner', 'search_read')

    def test_invalid_configuration(self):
        for url in ('http://example.invalid', 'https://user:pass@example.invalid', 'https://example.invalid/path'):
            with self.assertRaises(ValueError): Client(url, 'db', [('x', 'read')])
        with self.assertRaises(ValueError): Client('https://example.invalid', 'db', [('x', 'write')])
        with self.assertRaises(ValueError): Client('https://example.invalid', 'db', [('x', 'read')], float('nan'))

class TestFailures(unittest.TestCase):
    def setUp(self):
        self.client = Client('https://example.invalid', 'synthetic', [('x', 'read')])

    @patch('odoo_https.client.http.client.HTTPSConnection', side_effect=TimeoutError('secret detail'))
    def test_timeout_redacted(self, _connection):
        with self.assertRaises(TransportError) as error:
            self.client.call('user', 'secret', 'x', 'read')
        self.assertEqual(str(error.exception), 'Request failed')
        self.assertIsNone(error.exception.__cause__)

    @patch('odoo_https.client.http.client.HTTPSConnection', side_effect=__import__('ssl').SSLError('private detail'))
    def test_tls_error_redacted(self, _connection):
        with self.assertRaises(TransportError) as error:
            self.client.call('user', 'secret', 'x', 'read')
        self.assertEqual(str(error.exception), 'Request failed')
