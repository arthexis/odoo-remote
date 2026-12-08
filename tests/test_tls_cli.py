"""Exercise the real HTTPS client and stdin CLI against synthetic loopback RPC."""
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import xmlrpc.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class TLSCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        p = Path(cls.tmp.name)
        cls.cert = p / 'cert.pem'
        key = p / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-days', '1', '-subj', '/CN=localhost', '-addext',
                        'subjectAltName=DNS:localhost', '-keyout', str(key),
                        '-out', str(cls.cert)], check=True, capture_output=True)
        cls.calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                args, method = xmlrpc.client.loads(body)
                cls.calls.append((self.path, method, args))
                if method == 'authenticate':
                    result = 7 if args[2] == 'synthetic-password' else False
                elif method == 'execute_kw':
                    result = [{'id': 42}]
                else:
                    self.send_error(400)
                    return
                body = xmlrpc.client.dumps((result,), methodresponse=True).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/xml')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.addClassCleanup(cls.server.server_close)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cls.cert, key)
        cls.server.socket = ctx.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)

    def run_cli(self, *, host='localhost', trust=True, **overrides):
        request = dict(url=f'https://{host}:{self.server.server_port}', database='synthetic',
                       username='synthetic-user', password='synthetic-password',
                       model='res.partner', method='search_read',
                       allowlist=[['res.partner', 'search_read']], args=[[]],
                       kwargs={'fields': ['id']}, timeout=2)
        request.update(overrides)
        env = os.environ.copy()
        env.pop('SSL_CERT_FILE', None)
        env.pop('SSL_CERT_DIR', None)
        if trust:
            env['SSL_CERT_FILE'] = str(self.cert)
        return subprocess.run([sys.executable, '-m', 'odoo_https'], input=json.dumps(request),
                              text=True, capture_output=True, env=env, timeout=10)

    def test_trusted_tls_and_wire_contract(self):
        before = len(self.calls)
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), [{'id': 42}])
        self.assertEqual(self.calls[before:], [
            ('/xmlrpc/2/common', 'authenticate', ('synthetic', 'synthetic-user', 'synthetic-password', {})),
            ('/xmlrpc/2/object', 'execute_kw', ('synthetic', 7, 'synthetic-password', 'res.partner', 'search_read', [[]], {'fields': ['id']})),
        ])

    def test_untrusted_and_wrong_hostname_fail_closed(self):
        before = len(self.calls)
        for opts in ({'trust': False}, {'host': '127.0.0.1'}):
            with self.subTest(opts=opts):
                proc = self.run_cli(**opts)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(proc.stdout, '')
                self.assertEqual(proc.stderr.strip(), 'Request failed')
        self.assertEqual(len(self.calls), before)

    def test_bad_request_shapes_never_authenticate(self):
        before = len(self.calls)
        for opts in ({'database': 5}, {'allowlist': 'bad'}, {'args': {}},
                     {'kwargs': []}, {'model': []}):
            with self.subTest(opts=opts):
                proc = self.run_cli(**opts)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(proc.stderr.strip(), 'Request failed')
        self.assertEqual(len(self.calls), before)

    def test_denied_and_auth_failure(self):
        before = len(self.calls)
        proc = self.run_cli(method='write')
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(len(self.calls), before)
        proc = self.run_cli(password='wrong-synthetic-password')
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stderr.strip(), 'Request failed')
        self.assertEqual(len(self.calls), before + 1)
