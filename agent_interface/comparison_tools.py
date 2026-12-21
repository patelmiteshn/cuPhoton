"""Stage-specific MCP tools using the dashboard's existing serialized scheduler."""
import json,time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import quote
NAMES={'detector','alignment','subtraction','dipole_fit'}
STAGES={'detector':('Load',0),'alignment':('Align',1),'subtraction':('Subtract',2),'dipole_fit':('Fit',3)}
BASE='http://127.0.0.1:8765'

def request(path,body=None):
    req=Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=15) as response:return json.load(response)
    except HTTPError as exc:
        detail=json.loads(exc.read());raise ValueError(detail.get('error',str(exc))) from exc

def receipt(tool,run):
    name,index=STAGES[tool];stage=next((s for s in run.get('stages',[]) if s['name']==name),None)
    status=stage['status'] if stage else ('not_run' if run['status'] in {'complete','failed'} else 'pending')
    files=run.get('figures',[]);preview=files[index] if len(files)>index and stage and status in {'complete','skipped'} else None
    return {'tool':tool,'run_id':run['id'],'dataset_id':run['dataset_id'],'run_status':run['status'],'stage_status':status,'requested_stage':run.get('requested_stage','Save'),'stages':run.get('stages',[]),'preview_url':('/runs/'+quote(run['id'],safe='')+'/figs/'+quote(preview,safe='')) if preview else None,'backends':run.get('backends',{}),'shape_yx':run.get('shape_yx'),'flux_unit':run.get('flux_unit','display intensity'),'template_reconstructed':run.get('template_reconstructed',False),'registration':run.get('registration') if index>=1 else None,'metrics':run.get('metrics') if index>=2 else None,'dipole':run.get('dipole') if index==3 else None,'warnings':run.get('warnings',[]),'error':run.get('error')}

def execute(tool,dataset_id,kernel_sigma,run_id):
    if run_id is None:
        run_id=request('/api/run',{'sigma':kernel_sigma,'dataset_id':dataset_id,'stop_after':STAGES[tool][0]})['id']
        deadline=time.monotonic()+20
    else:deadline=time.monotonic()
    while True:
        run=next((r for r in request('/api/runs') if r['id']==run_id),None)
        if run is None:raise ValueError('Run not found: '+run_id)
        if run.get('dataset_id')!=dataset_id:raise ValueError('Run belongs to a different dataset')
        if run['status'] not in {'queued','running'} or time.monotonic()>=deadline:
            result=receipt(tool,run)
            if run['status'] in {'queued','running'}:result['next_step']='Call this tool again with the same dataset_id and returned run_id to inspect completion without rerunning.'
            return result
        time.sleep(.5)

def detector(dataset_id:str='real-demo-003',run_id:str|None=None)->dict:
    """Load a registered exploratory FITS pair (real-demo-003 PNG-derived or real-demo-004 calibrated Rubin reconstructed template) and render detector images on GPU. Runs Setup and Load only. Default real-demo-003 has dates removed. Returns stage timings, preview_url and warnings. Supply run_id to inspect an existing run without execution."""
    return execute('detector',dataset_id,1.6,run_id)

def alignment(dataset_id:str='real-demo-003',run_id:str|None=None)->dict:
    """Load and reproject a registered FITS exploratory pair with cuPhoton xRep; stops after Align. For real-demo-003 WCS is placeholder, so this does NOT measure actual registration. real-demo-004 uses its already shared calibrated Rubin grid. Returns correlation, valid fraction, timings and preview_url. run_id inspects without execution."""
    return execute('alignment',dataset_id,1.6,run_id)

def subtraction(dataset_id:str='real-demo-003',kernel_sigma:float=1.6,run_id:str|None=None)->dict:
    """Load, align and subtract a registered FITS exploratory pair using cuPhoton xPois. Stops after Subtract, no dipole fit. kernel_sigma 0.2–3 pixels. Returns RMS (display for real-demo-003, nJy for calibrated real-demo-004), kernel flux scale, timings and preview_url. PNG-derived FITS are not calibrated flux. run_id inspects without execution."""
    return execute('subtraction',dataset_id,kernel_sigma,run_id)

def dipole_fit(dataset_id:str='real-demo-003',kernel_sigma:float=1.6,run_id:str|None=None)->dict:
    """Run prerequisites Load/Align/Subtract then cuPhoton xFit and save results for a registered FITS exploratory pair. Reports fitted/skipped/not-converged honestly, peak residual fraction, parameters and preview_url. Convergence does not prove motion. run_id inspects without execution."""
    return execute('dipole_fit',dataset_id,kernel_sigma,run_id)

def register(mcp):
    for name in sorted(NAMES):mcp.tool()(globals()[name])
