"""Hosted acceptance: real Odoo XML-RPC through a loopback TLS proxy."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time
from odoo_https.client import Client, TransportError
from odoo_https.adapters import mcp_reader, permission_probe


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path in ('/xmlrpc/2/common', '/xmlrpc/2/object')
        body = self.rfile.read(int(self.headers['Content-Length']))
        upstream = http.client.HTTPConnection('app', 8069, timeout=10)
        try:
            upstream.request('POST', self.path, body, {'Content-Type': 'text/xml'})
            response = upstream.getresponse()
            raw = response.read(2*1024*1024+1)
            self.send_response(response.status)
            self.send_header('Content-Type', 'text/xml')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        finally:
            upstream.close()


def run():
    with tempfile.TemporaryDirectory() as d:
        cert, key = Path(d)/'cert.pem', Path(d)/'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                        '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
        os.environ['SSL_CERT_FILE'] = str(cert)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Proxy)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = Client(f'https://localhost:{server.server_port}', 'transport_ci',
                            [('crm.lead','search_read'), ('res.users','check_access_rights')], timeout=5)
            admin = lambda model: ('admin','synthetic-admin-only')
            limited = lambda model: ('fixture-limited','synthetic-limited-only')
            for _ in range(30):
                try:
                    client.check(*admin('crm.lead'))
                    break
                except TransportError:
                    time.sleep(1)
            else:
                raise AssertionError('Odoo authentication never became ready')
            result = mcp_reader(client, admin)('crm.lead', [['name','=','Synthetic transport opportunity']], ['id','name'], 2)
            records = json.loads(result['content'][0]['text'])
            assert len(records) == 1 and records[0]['name'] == 'Synthetic transport opportunity'
            assert permission_probe(client, admin, ['res.users'])['rights']['res.users']['write'] is True
            assert permission_probe(client, limited, ['res.users'])['rights']['res.users']['write'] is False
            try:
                client.call(*admin('crm.lead'), 'crm.lead', 'write', [[records[0]['id']], {'name':'denied'}])
            except TransportError:
                pass
            else:
                raise AssertionError('mutation accepted')
            assert client.call(*admin('crm.lead'), 'crm.lead', 'search_read', [[['id','=',records[0]['id']]]], {'fields':['name']})[0]['name'] == records[0]['name']
            print('ODOO_HTTPS_MCP_ACCEPTANCE_OK')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == '__main__':
    run()
