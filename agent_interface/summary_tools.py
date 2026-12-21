"""Generate Rubin Summary products in isolated runs, preserving dashboard assets."""
import json,re,subprocess,sys,time,uuid
from pathlib import Path
from data_store import DATA
BASE=Path(__file__).resolve().parent
DATASET='real-demo-ia-001'
RUNS=DATA/'outputs/imageanalysis'/DATASET/'runs'
VIEWS={
 'overview':('00_full_detector.png','Visit, reconstructed template, and supplied difference.'),
 'objects_on_visit':('02_objects_on_visit.png','Visit detections: yellow stationary sources; orange sources with residuals.'),
 'difference_classes':('03_difference_classes.png','Heuristic difference categories, bright-star residuals and cosmic-ray candidates.'),
 'stationary_object':('04_stationary_object.png','Visit, reconstructed template, and difference for a stationary source.'),
 'bright_star_residual':('05_bright_star_residual.png','Bright-star subtraction residual; a red/blue pattern does not establish motion.'),
 'streaks':('06_bogus_streaks.png','STREAK mask regions; interpolated flux may be faint in the difference.'),
 'streak_crossing':('06b_streak_crossing.png','Visit, reconstructed template, and difference at a streak crossing.'),
 'cosmic_ray':('07_bogus_cosmic_ray.png','Compact cosmic-ray candidate from the teaching workflow, not a classifier score.')}
NAMES={'generate_summary'}|{'generate_'+key for key in VIEWS}
WARNINGS=['CPU NumPy/SciPy teaching analysis, not GPU processing or trained classification.',
 'Template is reconstructed as visit minus supplied difference; the separate coadd is on another grid.',
 'Categories overlap; labels are heuristic. Hardcoded zero movers is excluded from returned measurements.',
 'xScan labels are teaching labels. Template cutout variance is not propagated uncertainty.']
def validate_dataset(dataset_id):
 if dataset_id not in {'real-demo-ia-001','real-demo-ia-002'}:raise ValueError('Unknown Image Analysis dataset')
 return DATA/'inputs/imageanalysis'/dataset_id

def datasets():
 return [{'id':name,'files':[p.name for p in sorted(validate_dataset(name).glob('*.fits'))]} for name in ('real-demo-ia-001','real-demo-ia-002') if validate_dataset(name).is_dir()]

def run_path(run_id,dataset_id=DATASET):
 if not isinstance(run_id,str) or not re.fullmatch(r'[0-9a-f]{32}',run_id):raise ValueError('Invalid Summary run ID')
 validate_dataset(dataset_id)
 return (RUNS if dataset_id==DATASET else DATA/'outputs/imageanalysis'/dataset_id/'runs')/run_id

def write_report(folder,report):
 temp=folder/'report.tmp'
 temp.write_text(json.dumps(report,indent=2));temp.replace(folder/'report.json')

def receipt(view,run):
 result={k:v for k,v in run.items() if k!='analyses'}
 result['analyses']=run.get('analyses',{}) if view=='summary' else {view:run.get('analyses',{}).get(view,{'status':'pending' if run['status'] in {'queued','running'} else 'unavailable'})}
 if run['status'] in {'queued','running'}:result['next_step']='Call the same tool with this run_id to inspect completion without rerunning.'
 return result

def execute(view,dataset_id=DATASET,run_id=None):
 validate_dataset(dataset_id)
 if view!='summary' and view not in VIEWS:raise ValueError('Unknown Summary analysis')
 if run_id is None:
  run_id=uuid.uuid4().hex;folder=run_path(run_id,dataset_id);folder.mkdir(parents=True)
  write_report(folder,{'run_id':run_id,'dataset_id':dataset_id,'status':'queued','warnings':WARNINGS})
  with (folder/'run.log').open('wb') as log:
   subprocess.Popen([sys.executable,str(BASE/'summary_tools.py'),run_id,dataset_id],cwd=BASE,stdout=log,stderr=log,start_new_session=True)
  deadline=time.monotonic()+20
 else:folder=run_path(run_id,dataset_id);deadline=time.monotonic()
 while True:
  if not (folder/'report.json').is_file():raise ValueError('Summary run not found')
  run=json.loads((folder/'report.json').read_text())
  if run['status'] not in {'queued','running'} or time.monotonic()>=deadline:return receipt(view,run)
  time.sleep(.5)

def worker(run_id,dataset_id=DATASET):
 import fcntl,hashlib,importlib.util
 from astropy.io import fits
 from PIL import Image
 from imaging_tools import save_image
 folder=run_path(run_id,dataset_id);report=json.loads((folder/'report.json').read_text());started=time.monotonic()
 try:
  RUNS.mkdir(parents=True,exist_ok=True)
  with (RUNS/'.generation.lock').open('a') as lock:
   try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:raise RuntimeError('Another Summary generation is running. Retry after it finishes.')
   report['status']='running';write_report(folder,report)
   spec=importlib.util.spec_from_file_location('rubin_summary_generator',BASE/'rubin_DP1/run_realbogus_demo.py')
   module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
   module.SRC=validate_dataset(dataset_id)
   module.OUTPUT=folder;module.IMG=folder/'images';module.XSCAN=folder/'xcans';module.CUT=module.IMG/'cutouts'
   module.title_bar=lambda im,text:im
   sources={}
   for name in ('visit.fits','template.fits','difference.fits'):
    path=module.SRC/name
    with path.open('rb') as stream:sources[name]={'path':str(path),'sha256':hashlib.file_digest(stream,'sha256').hexdigest()}
    if name!='template.fits':
     with fits.open(path) as hdus:
      for key,value in module.BIT.items():
       if hdus['MASK'].header.get('MP_'+key)!=value:raise ValueError('Mask definition differs from validated workflow: '+key)
   report['inputs']=sources
   from astropy.wcs import WCS
   import numpy as np
   with fits.open(module.SRC/'visit.fits') as vh, fits.open(module.SRC/'difference.fits') as dh:
    unmatched=vh[0].header.get('OBSID')!=dh[0].header.get('OBSID')
    points=np.array([[0,0],[100,100],[1000,1000]])
    if vh['IMAGE'].shape!=dh['IMAGE'].shape:raise ValueError('Visit and difference array dimensions differ')
    unmatched=unmatched or not np.allclose(WCS(vh['IMAGE'].header).all_pix2world(points,0),WCS(dh['IMAGE'].header).all_pix2world(points,0),atol=1e-7,rtol=0)
    if unmatched:
     if dataset_id!='real-demo-ia-002':raise ValueError('Visit and difference must share an observation and pixel grid')
     report['exploratory_unmatched']=True
     report['warnings']=report['warnings']+['User-authorized unmatched products: visit 000106 with difference 000105. Pixel-index comparison only, no WCS registration. Derived template is arithmetic only; residual/stationary classifications are not scientifically matched measurements.']
    header=vh[0].header.copy();header.extend(vh['IMAGE'].header,update=True)
   module.main()
   for cutout in module.CUT.glob('*.fits'):
    with fits.open(cutout,mode='update') as hdus:
     hdus[0].header.remove('COMMENT',remove_all=True,ignore_missing=True)
     hdus[0].header['COMMENT']='Generated for '+dataset_id+'; see run report for input hashes and limitations.'
     if unmatched:hdus[0].header['COMMENT']='Exploratory unmatched observations; pixel-index arithmetic only.'

   counts=json.loads((folder/'counts.json').read_text());counts.pop('moving_objects_off_stars',None);counts.pop('notes',None)
   counts.update(visit=str(header.get('LSST BUTLER DATAID VISIT',header.get('OBSID','Unknown'))),date=header.get('DATE-BEG'),detector='_'.join(str(header.get(k,'Unknown')) for k in ('RAFTBAY','CCDSLOT')),field=str(header.get('OBJECT','Unknown')))
   (folder/'counts.json').write_text(json.dumps(counts,indent=2))
   analyses={}
   for key,(filename,caption) in VIEWS.items():
    path=module.IMG/filename;entry={'caption':caption,'status':'unavailable'}
    if path.is_file():
     with Image.open(path) as image:entry.update(save_image(image))
     entry['status']='complete'
    else:entry['reason']='The workflow did not produce a qualifying example.'
    analyses[key]=entry
   report.update(status='complete',backend='numpy/scipy CPU',counts=counts,analyses=analyses,output_folder=str(folder),generated_scope='All Summary analyses share one generation run; run_id reuses results.')
 except (Exception,SystemExit) as exc:report.update(status='failed',error=str(exc))
 finally:
  report['elapsed_seconds']=round(time.monotonic()-started,3);write_report(folder,report)
  if report['status']=='complete':
   latest=folder.parent.parent/'latest.json';temp=latest.with_suffix('.tmp');temp.write_text(json.dumps({'run_id':run_id}));temp.replace(latest)

def generate_summary(dataset_id:str=DATASET,run_id:str|None=None)->dict:
 """Generate all eight Image Analysis Summary views from Rubin FITS. CPU teaching analysis, not trained classification. Saves separate outputs without changing dashboard images. Returns measured counts and image URLs. Pass run_id to poll/reuse results."""
 return execute('summary',dataset_id,run_id)

def make_tool(view):
 def tool(dataset_id:str=DATASET,run_id:str|None=None)->dict:return execute(view,dataset_id,run_id)
 tool.__name__='generate_'+view
 tool.__doc__='Generate '+view.replace('_',' ')+' from Rubin FITS: '+VIEWS[view][1]+' Executes the shared CPU Summary workflow in a new run; returns this preview and measured counts. Preserves dashboard images. Not a trained classifier. Supply run_id to poll or select this view from an existing Summary run without recomputing.'
 return tool
for _view in VIEWS:globals()['generate_'+_view]=make_tool(_view)
def register(mcp):
 for name in sorted(NAMES):mcp.tool()(globals()[name])
if __name__=='__main__':worker(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else DATASET)
