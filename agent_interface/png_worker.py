"""CPU-only exploratory comparison of immutable rendered PNG inputs."""
import sys,time,traceback
from pathlib import Path
import numpy as np
import data_store
from png_analysis import normalize_bright,load_png,register,subtract,fit_dipole,preview,skip_preview

def run(folder,sigma,dataset_id):
    d=data_store.dataset(dataset_id)
    report=dict(id=folder.name,dataset_id=d['id'],label=folder.name+' · '+d['label'],kind='png-exploratory',workflow='png-exploratory-v1',synthetic=False,status='running',started=time.time(),kernel_sigma=sigma,stages=[],backend='CPU · NumPy / SciPy',warnings=['Exploratory rendered PNG comparison: display luminance only; no calibrated flux, WCS, variance or scientific significance.'],captions={'detector':'Cropped, downsampled PNG display luminance.','alignment':'Global affine registration from star-like features. Gray marks excluded pixels.','subtraction':'Brightness-adjusted science minus template. Red positive, blue negative; gray excluded.','dipolefit':'Heuristic local dipole fit, only attempted when global registration passes quality checks.'})
    def save():data_store.write_json(folder/'report.json',report)
    def stage(name):print('Stage:',name,flush=True);report['stages'].append({'name':name,'status':'running'});save()
    def done():report['stages'][-1]['status']='complete';save()
    try:
        stage('Load');paths={r:data_store.input_path(d,r,verify=True) for r in ('template','science')};report['input_checksums']={r:data_store.checksum(p) for r,p in paths.items()};report['worker_sha256']=data_store.checksum(Path(__file__));report['analysis_sha256']=data_store.checksum(Path(__file__).with_name('png_analysis.py'))
        crop=d.get('preprocessing',{}).get('crop_xyxy');ref,rv,ri=load_png(paths['template'],crop);sci,sv,si=load_png(paths['science'],crop);report['inputs']={'template':ri,'science':si};done()
        threshold=d.get('preprocessing',{}).get('brightness_threshold')
        if threshold is not None:
            stage('Normalize / threshold');ref,rnorm=normalize_bright(ref,rv,threshold);sci,snorm=normalize_bright(sci,sv,threshold)
            report['preprocessing']={'template':rnorm,'science':snorm}
            report['captions']['detector']='Per-image min-max normalized to 0–1; values strictly above '+str(threshold)+' retained, all others zeroed.'
            report['warnings'].append('Thresholded analysis: faint pixels were zeroed before registration. Residuals and fits apply only to these transformed images.')
            np.savez_compressed(folder/'products/preprocessed.npz',template=ref,science=sci,template_valid=rv,science_valid=sv)
            preview(folder/'previews/01_loaded_fits.png',[('',ref),('',sci)],'Min-max normalized · pixels > '+str(threshold)+' retained; others zeroed')
            report['figures']=['01_loaded_fits.png'];done()
        stage('Align');aligned,valid,reg=register(ref,sci,rv,sv,d.get('preprocessing',{}).get('mosaic_grid'),thresholded=threshold is not None);report['registration']=reg;done()
        stage('Subtract');diff,valid,metrics=subtract(ref,aligned,valid,sigma);report['metrics']=metrics
        if metrics['display_gain']<.101 or metrics['display_gain']>9.99:report['warnings'].append('Brightness gain reached its fitting bound; subtraction is poorly constrained and should not be interpreted scientifically.')
        done()
        force_fit=d.get('preprocessing',{}).get('force_dipole_fit',False) is True
        report['force_dipole_fit']=force_fit
        if force_fit:
            report['warnings'].append('Forced exploratory dipole fit: alignment quality gate bypassed by user request; fit results are unreliable and do not establish motion.')
            report['captions']['dipolefit']='Forced exploratory shape fit despite weak alignment. Optimizer convergence does not validate the result.'
        stage('Fit');fit,stamp=fit_dipole(diff,valid,reg,metrics['robust_display_scatter'],force=force_fit)
        fit['forced']=force_fit;fit['alignment_quality_passed']=reg['fit_eligible'];report['dipole']=fit;done()

        if fit['status']=='skipped':report['stages'][-1]['status']='skipped';report['warnings'].append(fit['reason'])
        stage('Plot');p=folder/'previews'
        preview(p/'01_loaded_fits.png',[('',ref),('',sci)],('Pixels > '+str(threshold)+' retained; others zeroed' if threshold is not None else 'Cropped renderings · normalized display luminance · working pixels'))
        preview(p/'02_xrep_aligned.png',[('Template',ref),('Aligned science',aligned)],'Global affine only · seams / local distortions can remain',valid)
        preview(p/'03_subtraction.png',[('Science minus adjusted template',diff)],'Red: positive · blue: negative · gray: excluded · display units',valid,True)
        if stamp:preview(p/'04_dipole.png',list(zip(['Candidate','Model','Residual'],stamp)),('FORCED fit · weak alignment · unreliable' if force_fit and not reg['fit_eligible'] else 'Exploratory shape fit · no calibrated significance'),signed=True)
        else:skip_preview(p/'04_dipole.png',fit['reason'])
        if stamp:np.savez_compressed(folder/'products/dipole_fit.npz',candidate=stamp[0],model=stamp[1],residual=stamp[2])
        np.savez_compressed(folder/'products/exploration.npz',reference=ref,aligned_science=aligned,difference=diff,valid=valid)
        data_store.write_json(folder/'products/registration.json',reg);done();report['figures']=['01_loaded_fits.png','02_xrep_aligned.png','03_subtraction.png','04_dipole.png'];report['status']='complete'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc)
        if report['stages']:report['stages'][-1]['status']='failed'
        traceback.print_exc()
    report['finished']=time.time();save();print('Status:',report['status'],flush=True)
    for warning in report['warnings']:print('Warning:',warning,flush=True)
if __name__=='__main__':run(Path(sys.argv[1]),float(sys.argv[2]),sys.argv[3])
