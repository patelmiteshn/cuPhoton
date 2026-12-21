"""Polling cache refresh and streamed HTTP response regressions."""
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import chat_jobs
import server


class PollingTests(unittest.TestCase):
    def test_append_partial_line_replace_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'job.jsonl'
            job = {'id':'job','status':'running','started':0}
            with patch.object(chat_jobs, 'STORE', Path(tmp)), patch.object(chat_jobs, 'JOBS', [job]):
                chat_jobs._events.cache_clear()
                self.assertEqual(chat_jobs.snapshot()['jobs'][0]['partial'], '')
                path.write_text(json.dumps({'type':'delta','text':'hello'})+'\n{"type":')
                self.assertEqual(chat_jobs.snapshot()['jobs'][0]['partial'], 'hello')
                chat_jobs.snapshot()
                self.assertEqual(chat_jobs._events.cache_info().misses, 1)
                with path.open('a') as f:f.write('"delta","text":" world"}\n')
                self.assertEqual(chat_jobs.snapshot()['jobs'][0]['partial'], 'hello world')
                replacement=path.with_suffix('.tmp')
                replacement.write_text('{"type":"delta","text":"new"}\n')
                replacement.replace(path)
                self.assertEqual(chat_jobs.snapshot()['jobs'][0]['partial'], 'new')
                path.unlink()
                self.assertEqual(chat_jobs.snapshot()['jobs'][0]['partial'], '')


class HttpTests(unittest.TestCase):
    def test_streamed_download_and_invalid_json_body(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(http.server_port)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'payload.fits';payload=b'fits-data'*300000;path.write_bytes(payload)
                with patch.object(server.data_store,'resolve_download',return_value=path), patch.object(Path,'read_bytes',side_effect=AssertionError('buffered download')):
                    with urlopen(base+'/runs/test/fits/payload.fits') as response:
                        self.assertEqual(int(response.headers['Content-Length']),len(payload))
                        self.assertEqual(response.read(),payload)
            for value in [[],None,'text',5]:
                req=Request(base+'/api/run',data=json.dumps(value).encode(),headers={'Content-Type':'application/json'})
                with self.assertRaises(HTTPError) as caught:urlopen(req)
                self.assertEqual(caught.exception.code,400)
        finally:
            http.shutdown();http.server_close();thread.join()

class GatewayStreamingTests(unittest.TestCase):
    def test_gateway_forwards_bounded_chunks_and_headers(self):
        import os
        from email.message import Message
        from unittest.mock import MagicMock
        with patch.dict(os.environ, {'PHOTON_PUBLIC_PASSWORD':'test-only'}):
            import public_server as gateway
        payload=b'x'*(2*1024*1024+7)
        class Response(io.BytesIO):
            status=200
            headers=Message()
            def read(self, size=-1):
                if not 0<size<=1024*1024:raise AssertionError('unbounded read')
                return super().read(size)
        response=Response(payload)
        response.headers['Content-Length']=str(len(payload))
        handler=object.__new__(gateway.Gateway)
        handler.headers={'Authorization':gateway.EXPECTED}
        handler.path='/runs/test/products/data.npz';handler.command='GET';handler.wfile=io.BytesIO()
        handler.send_response=MagicMock();handler.send_header=MagicMock();handler.end_headers=MagicMock()
        with patch.object(gateway,'urlopen',return_value=response):handler.forward()
        self.assertEqual(handler.wfile.getvalue(),payload)
        handler.send_header.assert_any_call('Content-Length',str(len(payload)))


if __name__=='__main__':unittest.main()
