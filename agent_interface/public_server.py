"""Password-protected dashboard gateway with optional direct TLS."""
import base64
import hmac
import os
import ssl
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError

PASSWORD = os.environ['PHOTON_PUBLIC_PASSWORD']
USERNAME = os.environ.get('PHOTON_PUBLIC_USERNAME', 'researcher')
if not USERNAME or ':' in USERNAME or not PASSWORD:
    raise RuntimeError('A username and password are required')
EXPECTED = 'Basic ' + base64.b64encode((USERNAME + ':' + PASSWORD).encode()).decode()

class GatewayServer(ThreadingHTTPServer):
    """Perform TLS negotiation in connection threads, never the accept loop."""
    request_queue_size = 64
    tls_context = None

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(5)
            if self.tls_context is not None:
                request = self.tls_context.wrap_socket(request, server_side=True)
            request.settimeout(30)
        except OSError:
            self.shutdown_request(request)
            return
        super().process_request_thread(request, client_address)


class Gateway(BaseHTTPRequestHandler):
    def forward(self):
        if not hmac.compare_digest(self.headers.get('Authorization', ''), EXPECTED):
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="cuPhoton Dashboard", charset="UTF-8"')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if not self.path.startswith('/') or self.path.startswith('//'):
            self.send_error(400)
            return
        data = None
        if self.command == 'POST':
            origin = self.headers.get('Origin')
            if origin and origin != 'https://' + self.headers.get('Host', ''):
                self.send_error(403)
                return
            try: size = int(self.headers.get('Content-Length', '0'))
            except ValueError: size = 0
            if not 0 < size <= 20000:
                self.send_error(400)
                return
            data = self.rfile.read(size)
        # Only forward to the existing local service. Credentials never leave this gateway.
        request = Request('http://127.0.0.1:8765' + self.path, data=data,
                          headers={'Content-Type':'application/json'}, method=self.command)
        try:
            try: response = urlopen(request, timeout=30)
            except HTTPError as exc: response = exc
            with response:
                self.send_response(response.status)
                self.send_header('Content-Type', response.headers.get('Content-Type', 'application/octet-stream'))
                length = response.headers.get('Content-Length')
                if length is not None:
                    self.send_header('Content-Length', length)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('X-Frame-Options', 'DENY')
                self.end_headers()
                shutil.copyfileobj(response, self.wfile, length=1024*1024)
        except (OSError, TimeoutError):
            self.send_error(502, 'Dashboard unavailable')
    do_GET = forward
    do_POST = forward

if __name__ == '__main__':
    host = os.environ.get('PHOTON_PUBLIC_BIND', '127.0.0.1')
    cert = os.environ.get('PHOTON_TLS_CERT')
    key = os.environ.get('PHOTON_TLS_KEY')
    if host not in ('127.0.0.1', '::1', 'localhost') and not (cert and key):
        raise RuntimeError('Network access requires TLS')
    server = GatewayServer((host, 8766), Gateway)
    if cert and key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        server.tls_context = context
    server.serve_forever()
