"""Dataset catalog and append-only result storage for the dashboard."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid
from urllib.parse import unquote, urlsplit

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get('CUPHOTON_DATA_DIR', str(BASE.parent/'data'))).resolve()
DEFAULT_PAIR = 'synthetic-demo-001'

def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def write_json(path, value):
    path = Path(path)
    temp = path.with_name('.'+path.name+'.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')
    temp.replace(path)

def datasets():
    result=[]
    for group in ('observations','comparison-pairs'):
        for p in sorted((DATA/'inputs'/group).glob('*/dataset.json')):
            result.append(json.loads(p.read_text()))
    return result

def dataset(dataset_id):
    if not isinstance(dataset_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]+',dataset_id):
        raise ValueError('Invalid dataset ID')
    found=[d for d in datasets() if d['id']==dataset_id]
    if len(found)!=1: raise ValueError('Unknown or ambiguous dataset')
    return found[0]

def input_path(d, role, verify=False):
    item=d['files'][role]
    p=(DATA/item['path']).resolve()
    if not p.is_relative_to(DATA/'inputs') or not p.is_file():
        raise ValueError('Dataset input is missing or outside inputs')
    if verify and checksum(p)!=item['sha256']:
        raise ValueError('Dataset input checksum mismatch: '+role)
    return p

def reports():
    result=[]
    for task in ('analysis','comparison'):
        for p in (DATA/'outputs'/task).glob('*/*/report.json'):
            result.append(json.loads(p.read_text()))
    return sorted(result,key=lambda r:r['started'],reverse=True)

def run_folder(run_id):
    if not isinstance(run_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]+',run_id):
        raise ValueError('Invalid run ID')
    paths=[p for task in ('analysis','comparison') for p in (DATA/'outputs'/task).glob('*/'+run_id) if p.is_dir()]
    if len(paths)!=1: raise ValueError('Unknown or ambiguous run')
    return paths[0]

def create_run(d, task, run_id=None):
    expected='observation' if task=='analysis' else 'comparison-pair'
    if task not in ('analysis','comparison') or d['kind']!=expected:
        raise ValueError('Dataset does not support this task')
    run_id=run_id or time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    if not re.fullmatch(r'[a-zA-Z0-9_-]+',run_id): raise ValueError('Invalid run ID')
    folder=DATA/'outputs'/task/d['id']/run_id
    folder.mkdir(parents=True,exist_ok=False)
    input_dir='input-files' if d.get('workflow')=='png-exploratory-v1' else 'fits'
    (folder/'previews').mkdir();(folder/'products').mkdir();(folder/input_dir).mkdir()
    (folder/'figs').symlink_to('previews',target_is_directory=True)
    for role,item in d['files'].items():
        source=input_path(d,role,verify=True)
        name=item.get('original_filename','original.fits') if role=='original' else role+source.suffix.lower()
        if Path(name).name!=name: raise ValueError('Invalid input filename')
        (folder/input_dir/name).symlink_to(os.path.relpath(source,folder/input_dir))
    write_json(folder/'inputs.json',{'dataset_id':d['id'],'files':d['files']})
    # Preserve paths used by older scripts; web URLs use resolve_download below.
    aliases=BASE/'runs';aliases.mkdir(exist_ok=True)
    alias=aliases/run_id
    if not alias.exists():alias.symlink_to(os.path.relpath(folder,aliases),target_is_directory=True)
    return folder

def resolve_download(url):
    parts=unquote(urlsplit(url).path).split('/')
    if len(parts)<4 or parts[1]!='runs' or any(x in ('.','..','') for x in parts[2:]):return None
    try:folder=run_folder(parts[2])
    except ValueError:return None
    relative=parts[3:]
    if len(relative)==1 and relative[0] in ('report.json','run.log','inputs.json'):
        path=folder/relative[0]
    elif len(relative)==2 and relative[0] in ('figs','previews','products','fits','input-files'):
        path=folder/relative[0]/relative[1]
        if path.suffix not in ('.png','.fits','.json','.npz'):return None
    else:return None
    resolved=path.resolve()
    if relative[0] in ('fits','input-files'):
        d=json.loads((folder/'inputs.json').read_text())
        if resolved not in [input_path(d,role) for role in d['files']]:return None
    elif not resolved.is_relative_to(folder.resolve()):return None
    return resolved if resolved.is_file() else None

def register_observation(source):
    """Copy a supplied FITS into the immutable input catalog, without changing it."""
    import shutil
    from astropy.io import fits
    source=Path(source).resolve()
    digest=checksum(source)
    for d in datasets():
        if d['kind']=='observation' and d['files']['original']['sha256']==digest:
            input_path(d,'original',verify=True);return d
    with fits.open(source) as hdus:
        planes=[{'name':h.name,'width':h.header.get('NAXIS1'),'height':h.header.get('NAXIS2'),'unit':h.header.get('BUNIT','')} for h in hdus if h.name in ('IMAGE','MASK','VARIANCE') and h.header.get('NAXIS')==2]
        if not planes:raise ValueError('FITS has no supported image planes')
        detector=str(hdus[0].header.get('CCDSLOT','')).strip()
        filter_name=str(hdus[0].header.get('FILTER','')).strip()
    label=('LSST ComCam '+detector) if 'LSSTComCam' in source.name else source.stem
    slug=re.sub(r'[^a-z0-9]+','-',label.lower()).strip('-')[:48]
    key=slug+'-'+digest[:8];folder=DATA/'inputs/observations'/key
    folder.mkdir(parents=True,exist_ok=False)
    target=folder/'original.fits';shutil.copy2(source,target)
    if checksum(target)!=digest:raise ValueError('Input copy verification failed')
    target.chmod(0o444)
    d={'schema_version':1,'id':key,'label':label,'kind':'observation','synthetic':False,'filter':filter_name,'detector':detector,'planes':planes,'created':time.time(),'files':{'original':{'path':target.relative_to(DATA).as_posix(),'original_filename':source.name,'sha256':digest}},'tasks':['analysis']}
    write_json(folder/'dataset.json',d);return d
