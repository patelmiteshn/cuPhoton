"""A stalled TLS client must not block healthy dashboard connections."""
import os,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch
from urllib.request import urlopen
with patch.dict(os.environ,{'PHOTON_PUBLIC_PASSWORD':'test-only','PHOTON_PUBLIC_USERNAME':'test'}):
    from public_server import GatewayServer
class ProbeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200);self.send_header('Content-Length','2');self.end_headers();self.wfile.write(b'OK')
    def log_message(self,*args):pass
class GatewayTests(unittest.TestCase):
    def test_idle_handshakes_do_not_block_https(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert=Path(tmp)/'cert.pem';key=Path(tmp)/'key.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            server=GatewayServer(('127.0.0.1',0),ProbeHandler);context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.tls_context=context
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();idle=[]
            try:
                for _ in range(4):idle.append(socket.create_connection(server.server_address,timeout=2))
                with urlopen('https://127.0.0.1:'+str(server.server_port),context=ssl._create_unverified_context(),timeout=2) as response:
                    self.assertEqual(response.read(),b'OK')
            finally:
                for connection in idle:connection.close()
                server.shutdown();server.server_close();thread.join(timeout=2)
