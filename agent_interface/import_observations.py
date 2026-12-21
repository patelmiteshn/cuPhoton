"""Register supplied FITS inputs and write separate analysis preview runs."""
import argparse
import json
from pathlib import Path
import time
import observations
import data_store

BASE=Path(__file__).resolve().parent

def import_all(paths=None):
    selected=None
    if paths:
        selected={data_store.register_observation(p)['id'] for p in paths}
    results=[]
    for item in observations.catalog():
        if selected is not None and item['id'] not in selected:continue
        if item.get('error') or not item['planes']:raise ValueError('Unreadable observation: '+item['filename'])
        d=data_store.dataset(item['id'])
        source=data_store.input_path(d,'original',verify=True)
        folder=data_store.create_run(d,'analysis')
        report=dict(id=folder.name,dataset_id=d['id'],label=d['label']+' · imported difference image',status='running',kind='observation',synthetic=False,started=time.time(),source_filename=d['files']['original']['original_filename'],source_sha256=d['files']['original']['sha256'],filter=item['filter'],planes=item['planes'],figures=[],downloads=[{'label':'Original FITS','file':'fits/'+d['files']['original']['original_filename']}],stages=[],processing='CPU FITS decoding and display sampling only. No alignment, subtraction, detection, or fitting performed.',display='Sampled to at most 1200 pixels per axis, lower-left FITS origin. IMAGE: symmetric 99th-percentile absolute scale, blue negative/red positive. MASK: amber nonzero/black zero. VARIANCE: grayscale 1st–99th percentiles. Gray indicates non-finite values.')
        data_store.write_json(folder/'report.json',report)
        try:
            for plane in item['planes']:
                name=plane['name'].lower()+'.png'
                (folder/'previews'/name).write_bytes(observations.preview(item['id'],plane['name']))
                report['figures'].append(name)
            report.update(status='complete',stages=[{'name':n,'status':'complete'} for n in ['Import','Load','Preview']])
            (folder/'run.log').write_text('Created previews from immutable dataset '+d['id']+'\n')
        except Exception as exc:
            report.update(status='failed',error=str(exc));(folder/'run.log').write_text(str(exc)+'\n');raise
        finally:
            report['finished']=time.time();data_store.write_json(folder/'report.json',report)
        results.append(folder.name)
    return results

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files',nargs='*',help='FITS files to register; omit to create new previews for all registered observations')
    args=parser.parse_args()
    for run_id in import_all(args.files):print(run_id)
