"""Read-only Rubin DP1 inspection; never reruns or overwrites supplied products."""
from pathlib import Path
from data_store import DATA
import io,json,threading
import numpy as np
from PIL import Image
from astropy.io import fits
from astropy.wcs import WCS
ROOT=Path(__file__).resolve().parent/'rubin_DP1'
INPUT_ROOT=DATA/'inputs/imageanalysis/real-demo-ia-001'
OUTPUT_ROOT=DATA/'outputs/imageanalysis/real-demo-ia-001'
LOCK=threading.Lock();CACHE={}

def roots(dataset_id='real-demo-ia-001'):
    from summary_tools import validate_dataset,run_path
    validated_inputs=validate_dataset(dataset_id)
    inputs=INPUT_ROOT if dataset_id=='real-demo-ia-001' else validated_inputs
    outputs=OUTPUT_ROOT if dataset_id=='real-demo-ia-001' else DATA/'outputs/imageanalysis'/dataset_id
    latest=outputs/'latest.json'
    if latest.is_file():outputs=run_path(json.loads(latest.read_text())['run_id'],dataset_id)
    return inputs,outputs

def asset(name,dataset_id='real-demo-ia-001'):
    try:INPUT_ROOT,OUTPUT_ROOT=roots(dataset_id)
    except ValueError:return None
    return _asset(name, INPUT_ROOT, OUTPUT_ROOT)


def _asset(name, INPUT_ROOT, OUTPUT_ROOT):
    if not isinstance(name,str) or not name or Path(name).is_absolute() or '..' in Path(name).parts:return None
    if name.startswith(('inputs/','source-fits/')):
        relative=name.split('/',1)[1]
        if relative=='science.fits':relative='visit.fits'
        root=INPUT_ROOT;path=root/relative
    elif name=='dataset.json':root=INPUT_ROOT;path=root/name
    elif name in {'README.md','run_realbogus_demo.py'}:root=ROOT;path=root/name
    elif name=='counts.json' or name.startswith(('images/','xcans/','xscan/')):
        root=OUTPUT_ROOT;path=root/('xcans/'+name.split('/',1)[1] if name.startswith('xscan/') else name)
    else:return None
    path=path.resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or path.suffix not in {'.png','.fits','.npy','.json','.md','.py'}:return None
    return path


def catalog(dataset_id='real-demo-ia-001'):
    from summary_tools import datasets
    INPUT_ROOT,OUTPUT_ROOT=roots(dataset_id)
    if not (OUTPUT_ROOT/'counts.json').is_file():return {'dataset_id':dataset_id,'datasets':datasets(),'counts':{},'stamps':[],'assets':[],'ready':False}

    counts=json.loads((OUTPUT_ROOT/'counts.json').read_text());stamps=json.loads((OUTPUT_ROOT/'xcans/metadata.json').read_text()) if (OUTPUT_ROOT/'xcans/metadata.json').is_file() else []
    candidates=['counts.json','dataset.json','README.md','run_realbogus_demo.py']+['inputs/'+p.name for p in sorted(INPUT_ROOT.glob('*.fits'))]+[p.relative_to(OUTPUT_ROOT).as_posix() for group in ['images','xcans'] for p in sorted((OUTPUT_ROOT/group).rglob('*')) if p.is_file()]
    return {'counts':counts,'stamps':stamps,'assets':[name for name in candidates if _asset(name,INPUT_ROOT,OUTPUT_ROOT)],'dataset_id':dataset_id,'datasets':datasets(),'ready':True,'title_free':OUTPUT_ROOT.parent.name=='runs','run_id':OUTPUT_ROOT.name if OUTPUT_ROOT.parent.name=='runs' else None,'exploratory_unmatched':dataset_id=='real-demo-ia-002','input_folder':str(INPUT_ROOT),'output_folder':str(OUTPUT_ROOT), 'notes':['Existing Rubin difference product; no new subtraction or trained inference has been run.',('Exploratory unmatched observations: visit 000106 minus difference 000105 is arithmetic only, not a physical template. No WCS registration is performed.' if dataset_id=='real-demo-ia-002' else 'Template on visit grid is reconstructed as visit minus difference. Deep coadd is on a separate grid.'),'All stamp labels are teaching labels (0 = bogus), not classifier scores.','The script hardcodes moving_objects_off_stars=0; it is not a measured detection count.','Reconstructed-template uncertainty is not supplied; the provided template cutout reuses difference variance, not propagated template uncertainty.'],'processing':'CPU NumPy/SciPy teaching workflow; supplied products are preserved.'}

def exposures(dataset_id='real-demo-ia-001'):
    global CACHE
    INPUT_ROOT,_=roots(dataset_id)
    with LOCK:
        if CACHE.get('dataset_id')==dataset_id:return CACHE
        loaded={}
        for role in ['visit','difference']:
            with fits.open(INPUT_ROOT/(role+'.fits')) as h:
                loaded[role]={'image':np.array(h['IMAGE'].data,np.float32),'mask':np.array(h['MASK'].data,np.uint32),'variance':np.array(h['VARIANCE'].data,np.float32),'bits':{k[3:]:v for k,v in h['MASK'].header.items() if k.startswith('MP_')},'wcs':WCS(h['IMAGE'].header)}
        v,d=loaded['visit'],loaded['difference']
        points=np.array([[0,0],[1000,1000],[2000,2000],[4000,3900]])
        if v['image'].shape!=d['image'].shape or not np.allclose(v['wcs'].all_pix2world(points,0),d['wcs'].all_pix2world(points,0),atol=1e-7,rtol=0):
            if dataset_id!='real-demo-ia-002' or v['image'].shape!=d['image'].shape:raise ValueError('Visit and difference grids differ')
        # Publish a complete snapshot; in-flight renders retain their dataset.
        CACHE = {**loaded, 'dataset_id': dataset_id}
        return CACHE

def render(plane='visit',x=2036,y=2000,size=0,overlay='none',stamp=None,dataset_id='real-demo-ia-001'):
    _,OUTPUT_ROOT=roots(dataset_id)
    if plane not in ['visit','template','difference','mask','variance']:raise ValueError('Unknown image plane')
    if overlay not in ['none','STREAK','CR','SAT','BAD','DETECTED','DETECTED_NEGATIVE']:raise ValueError('Unknown mask overlay')
    if stamp is not None:
        if plane not in ['visit','template','difference']:raise ValueError('Stamp plane unavailable')
        if not 0<=stamp<len(np.load(OUTPUT_ROOT/'xcans/search.npy',mmap_mode='r')):raise ValueError('Invalid stamp')
        name={'visit':'search','template':'template','difference':'difference'}[plane]
        a=np.array(np.load(OUTPUT_ROOT/'xcans'/(name+'.npy'),mmap_mode='r')[stamp]);m=None
    else:
        data=exposures(dataset_id);v,d=data['visit'],data['difference'];h,w=v['image'].shape
        if size not in [0,96,240,480,960]:raise ValueError('Invalid zoom window')
        if not np.isfinite(x) or not np.isfinite(y):raise ValueError('Invalid image position')
        x=int(np.clip(x,0,w-1));y=int(np.clip(y,0,h-1))
        if size:
            x0=int(np.clip(x-size//2,0,w-size));y0=int(np.clip(y-size//2,0,h-size));sl=np.s_[y0:y0+size,x0:x0+size]
        else:sl=np.s_[:,:]
        m=d['mask'][sl]
        if plane=='visit':a=v['image'][sl]
        elif plane=='template':a=v['image'][sl]-d['image'][sl]
        elif plane=='variance':a=d['variance'][sl]
        elif plane=='mask':a=m
        else:a=d['image'][sl]
    finite=np.isfinite(a)
    if plane=='mask':
        key=overlay if overlay!='none' else 'STREAK';selected=(m & (1<<data['difference']['bits'][key]))!=0
        rgb=np.zeros((*a.shape,3),np.uint8);rgb[selected]=[255,160,40]
    elif plane=='difference':
        limit=max(1e-6,float(np.nanpercentile(np.abs(a[finite]),99))) if finite.any() else 1
        t=np.clip(np.nan_to_num(a)/limit,-1,1);rgb=(np.stack([np.where(t>=0,1,1+t),1-np.abs(t),np.where(t<=0,1,1-t)],-1)*255).astype(np.uint8)
    else:
        a=np.log1p(np.maximum(a,0)) if plane=='variance' else a
        lo,hi=np.percentile(a[finite],[1,99.5]) if finite.any() else (0,1)
        tone=np.clip((np.nan_to_num(a)-lo)/max(hi-lo,1e-6),0,1);rgb=np.repeat((tone*255).astype(np.uint8)[...,None],3,-1)
    rgb[~finite]=[70,70,70]
    if m is not None and overlay!='none' and plane!='mask':
        bit=data['difference']['bits'].get(overlay)
        if bit is not None:rgb[(m&(1<<bit))!=0]=[255,160,40]
    im=Image.fromarray(rgb);im.thumbnail((1100,1100),Image.Resampling.NEAREST if plane=='mask' else Image.Resampling.BILINEAR)
    b=io.BytesIO();im.save(b,format='PNG');return b.getvalue()
