"""Loopback-only research dashboard; same run store is exposed through MCP."""
import json
import data_store
import model_control
import chat_jobs
import gpu_monitor
import rubin_data
from urllib.parse import urlsplit,parse_qs,unquote
import shutil
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid
from urllib.request import urlopen
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
RUNS = BASE / 'runs'
RUNS.mkdir(exist_ok=True)
lock = threading.Lock()

def reports():
    return data_store.reports()

def start_run(sigma=1.6, dataset_id=None, stop_after=None):
    d = data_store.dataset(dataset_id or data_store.DEFAULT_PAIR)
    png = d.get('workflow') == 'png-exploratory-v1'
    if stop_after is not None and (stop_after not in {'Load','Align','Subtract','Fit','Save'} or d.get('workflow')!='fits-exploratory-v1'):
        raise ValueError('Stage tools require a registered FITS exploratory pair and a supported stage')
    if d.get('workflow') not in ('synthetic-demo-v1','png-exploratory-v1','fits-exploratory-v1'):
        raise ValueError('Unsupported comparison workflow')
    sigma = float(sigma)
    if not math.isfinite(sigma) or not (0 if png else 0.2) <= sigma <= 3:
        raise ValueError('Invalid blur sigma: use 0–3 working pixels for PNG or 0.2–3 for synthetic FITS')
    for role in ('science','template'):data_store.input_path(d,role,verify=True)
    if not png and d.get('notebook_sha256') != data_store.checksum(ROOT/'examples/imaging-pipeline/run_imaging_pipeline.ipynb'):
        raise ValueError('Notebook changed: register and validate a new synthetic dataset before execution')
    with model_control.LOCK, lock:
        model_control.check_run_allowed()
        if any(r['status'] in ('queued', 'running') for r in reports()):
            raise ValueError('A run is already active; wait for it to finish')
        run_id = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
        folder = data_store.create_run(d, 'comparison', run_id)
        (folder / 'report.json').write_text(json.dumps(dict(id=run_id, dataset_id=d['id'], synthetic=d.get('synthetic',False), workflow=d['workflow'], kind='png-exploratory' if png else ('fits-exploratory' if d['workflow']=='fits-exploratory-v1' else 'comparison'), status='queued', kernel_sigma=sigma, started=time.time(), stages=[])))
        with (folder / 'run.log').open('w') as log:
            subprocess.Popen([str(ROOT / '.venv/bin/python'), str(BASE / ('png_worker.py' if png else ('fits_worker.py' if d['workflow']=='fits-exploratory-v1' else 'worker.py'))), str(folder), str(sigma), d['id']]+([stop_after] if stop_after else []), cwd=ROOT, stdout=log, stderr=log)
        return {'id': run_id}

class Handler(BaseHTTPRequestHandler):
    def send(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path):
        with path.open('rb') as stream:
            self.send_response(200)
            if path.name in {'pipeline-light.png', 'pipeline-dark.png'}:
                self.send_header('Cache-Control', 'private, max-age=86400')
            self.send_header('Content-Type', {'.js':'text/javascript; charset=utf-8', '.css':'text/css; charset=utf-8', '.html':'text/html; charset=utf-8', '.png':'image/png', '.json':'application/json'}.get(path.suffix, 'application/octet-stream'))
            self.send_header('Content-Length', str(os.fstat(stream.fileno()).st_size))
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile, length=1024*1024)

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=='/api/rubin/catalog':
            try:return self.send(rubin_data.catalog(parse_qs(url.query).get('dataset_id',['real-demo-ia-001'])[0]))
            except (ValueError,OSError) as exc:return self.send({'error':str(exc)},400)
        if url.path=='/api/rubin/image':
            try:
                q=parse_qs(url.query);get=lambda k,default:q.get(k,[default])[0]
                content=rubin_data.render(get('plane','visit'),float(get('x','2036')),float(get('y','2000')),int(get('size','0')),get('overlay','none'),int(get('stamp','0')) if 'stamp' in q else None,get('dataset_id','real-demo-ia-001'))
                self.send_response(200);self.send_header('Content-Type','image/png');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content);return
            except (ValueError,KeyError) as exc:return self.send({'error':str(exc)},400)
        if url.path.startswith('/rubin-assets/'):
            path=rubin_data.asset(unquote(url.path[len('/rubin-assets/'):]),parse_qs(url.query).get('dataset_id',['real-demo-ia-001'])[0])
            if path is None:return self.send({'error':'Not found'},404)
            return self.send_file(path)

        if self.path == '/api/chat/feed':
            return self.send(chat_jobs.snapshot())
        if self.path == '/api/gpu':
            return self.send(gpu_monitor.snapshot())
        if self.path in ('/api/health', '/api/models'):
            state = model_control.status()
            return self.send({**state, 'model_ready': state['ready']})
        if self.path == '/api/datasets':
            return self.send(data_store.datasets())
        if self.path == '/api/runs':
            return self.send(reports())
        pages = {'/pipeline-light.png':'dashboard/assets/pipeline-light.png', '/pipeline-dark.png':'dashboard/assets/pipeline-dark.png', '/':'dashboard/index.html', '/hermes':'dashboard/index.html', '/gpu':'dashboard/gpu.html','/hermes-markdown.js':'dashboard/hermes-markdown.js','/dashboard3.js':'dashboard/dashboard3.js','/dashboard3.css':'dashboard/dashboard3.css'}
        if self.path.startswith('/runs/'):
            path = data_store.resolve_download(self.path)
        elif self.path in pages:
            path = BASE/pages[self.path]
        elif re.fullmatch(r'/tool-artifacts/[0-9a-f]{32}\.(png|fits)',self.path):
            path = (BASE/self.path.lstrip('/')).resolve()
            if path.parent != (BASE/'tool-artifacts').resolve():path=None
        else:
            path = None
        allowed = path is not None
        if not allowed or not path.is_file():
            return self.send({'error': 'Not found'}, 404)
        return self.send_file(path)

    def do_POST(self):
        # Prevent cross-origin browser pages from launching computations.
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            return self.send({'error': 'Cross-origin request rejected'}, 403)
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 20000:
                raise ValueError('Invalid request size')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError('Request body must be a JSON object')
            if self.path == '/api/rubin/analyze':
                import summary_tools
                return self.send(summary_tools.generate_summary(body.get('dataset_id','real-demo-ia-001'),body.get('run_id')))
            if self.path == '/api/model':
                return self.send(model_control.switch(body.get('model'), reports))
            if self.path == '/api/run':
                return self.send(start_run(body.get('sigma', 1.6), body.get('dataset_id'), body.get('stop_after')))
            if self.path in ('/api/chat', '/api/chat/start'):
                question = str(body.get('question', '')).strip()
                if not question or len(question) > 4000:
                    raise ValueError('Enter a question of 1–4000 characters')
                prompt = 'You are the cuPhoton research assistant. Use the cuPhoton MCP tools for requested experiments and inspect results. Helper tools generate arrays and images referenced by artifact_id; pass these IDs to later tools, never invent arrays or paths. Their url fields are relative dashboard download links: include Markdown links for generated files. Helpers are CPU scene/rendering utilities; run_pipeline dispatches by dataset_id: synthetic-demo-001 executes the GPU experiment; real-demo-001 runs CPU PNG exploration. PNG runs are rendered display luminance, not calibrated flux or WCS. Read registration and warnings, never claim a skipped dipole fit succeeded or residuals prove motion. PNG metrics are display_rms/display_gain, not synthetic truth metrics. real-demo-004 uses calibrated Rubin nJy data with a reconstructed template (visit minus supplied difference), shared real WCS, FITS mask exclusions and unweighted fitting; its RMS is metrics.residual_rms_nJy. This is not independent subtraction validation. real-demo-003 executes cuPhoton Load/Align/Subtract/Fit on PNG-derived FITS; its identical placeholder WCS does not establish alignment. Read warnings; its RMS is display intensity, and it has no planted truth. Explain convergence separately from scientific adequacy. No variance is supplied: chi2 is unweighted SSE. Runs with synthetic=true are generated demo images. Runs with kind=observation are imported real difference images with preview-only processing; do not invent alignment, subtraction, fitting results or synthetic truth for them. Report measured values only from completed runs. A residual fraction near 1e-4 is small but is not machine precision. Distinguish percentages from fractions. Metric definitions: metrics.residual_fraction is exactly peak absolute dipole fit residual divided by peak absolute difference stamp; multiply it by 100 to report peak dipole error percent. metrics.centers_error_px contains coordinate errors in pixels, NEVER percentages. metrics.static_rms is static-scene residual RMS in image units. Do not invent a missing metric name or treat center errors as the dipole residual. Use detector, alignment, subtraction, and dipole_fit for requested individual comparison stages on real-demo-003. These tools execute prerequisites through the requested stage; they return measured stage status, timings, preview URLs and warnings. With run_id they inspect an existing run without executing again. For queued or running results, poll the same tool with its returned run_id. Do not claim later stages ran in an earlier-stage-only result. After a completed result, answer directly unless more actions were requested.\nCurrent runs:\n' + json.dumps(reports()[:8]) + '\nResearcher question:\n' + question
                if body.get('workspace')=='imagecomparison' and body.get('dataset_id'):
                    pair=data_store.dataset(body['dataset_id'])
                    prompt += '\nSelected comparison dataset: '+pair['id']+'. Use this dataset_id for requested comparison tools unless the user specifies another. Dataset notes: '+pair.get('notes','')
                if body.get('workspace')=='dashboard3':prompt += '\nRubin DP1 workspace: Use generate_objects_on_visit when asked to generate objects on visit. The generate_summary tool generates all eight Summary analyses; generate_overview, generate_difference_classes, generate_stationary_object, generate_bright_star_residual, generate_streaks, generate_streak_crossing, and generate_cosmic_ray select individual views. Default dataset is real-demo-ia-001. Each new call without run_id computes the shared CPU workflow in a separate output folder. Reuse run_id to retrieve other views or poll pending execution. Include returned image URLs in Markdown and report actual counts/status only. These are CPU teaching products, not new cuPhoton subtraction or trained xScan inference. Template on visit grid is visit minus difference; the deep coadd has a different WCS. Stamp labels are teaching labels, not classifier scores. For real-demo-ia-002 the user authorized unmatched visit 000106 and difference 000105 using pixel indices; explicitly label its results exploratory and do not claim valid residual or stationary classifications. The zero-mover count is hardcoded, not measured. Counts overlap. Do not invent model scores. Current provided summary: '+json.dumps(rubin_data.catalog(body.get('dataset_id') or 'real-demo-ia-001')['counts'])+' Selected Image Analysis dataset_id: '+(body.get('dataset_id') or 'real-demo-ia-001')+'. Use this ID for generation tools.'
                return self.send(chat_jobs.start(question, prompt))
            self.send({'error': 'Not found'}, 404)
        except subprocess.TimeoutExpired:
            self.send({'error': 'Hermes timed out; check the configured model server.'}, 504)
        except (ValueError, TypeError) as exc:
            self.send({'error': str(exc)}, 400)

if __name__ == '__main__':
    model_control.recover()
    ThreadingHTTPServer(('127.0.0.1', 8765), Handler).serve_forever()
