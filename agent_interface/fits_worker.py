"""cuPhoton notebook comparison operations on converted FITS, without demo truth."""
import ast,json,sys,time,traceback
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from scipy import ndimage,spatial
from astropy.io import fits
from astropy.wcs import WCS
import data_store as ds
from calibrated_fits import valid_pixels, BLOCKED
from cuphoton.xdr import batch_to_device
from cuphoton.xrep import BBox,Grid,build_stack_spec_from_fits,reproject_stack
from cuphoton.xpois import GaussianBasisComponent,solve_constant_kernel
from cuphoton.xfit import GaussianDipoleModel,fit_dipoles
from png_analysis import skip_preview
NOTEBOOK=Path(__file__).resolve().parents[1]/'examples/imaging-pipeline/run_imaging_pipeline.ipynb'

def notebook_renderers():
    wanted={'stretch_gray','stretch_div','label_panel','panel','panel_kernel','residual_colorbar','show_row'};nodes=[]
    for cell in json.loads(NOTEBOOK.read_text())['cells']:
        if cell['cell_type']!='code':continue
        for node in ast.parse(''.join(cell.get('source',[]))).body:
            if isinstance(node,ast.FunctionDef) and node.name in wanted:nodes.append(node)
    if {n.name for n in nodes}!=wanted:raise ValueError('Notebook plotting helpers changed')
    ns={'np':np,'Image':Image,'ImageDraw':ImageDraw,'ImageFont':ImageFont,'display':lambda obj:None}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(NOTEBOOK),'exec'),ns)
    return ns

def candidate_center(diff,valid,half=16):
    mask=ndimage.binary_erosion(valid,iterations=half+2)
    smooth=ndimage.gaussian_filter(np.where(valid,diff,0),1)
    values=diff[valid];scatter=max(1e-6,float(1.4826*np.median(np.abs(values-np.median(values)))))
    pos=np.argwhere(mask&(smooth==ndimage.maximum_filter(smooth,7))&(smooth>3*scatter))
    neg=np.argwhere(mask&(smooth==ndimage.minimum_filter(smooth,7))&(smooth<-3*scatter))
    if not len(pos) or not len(neg):return None
    pos=pos[np.argsort(smooth[tuple(pos.T)])[-100:]];dist,idx=spatial.cKDTree(neg).query(pos)
    good=np.where((dist>=3)&(dist<=14))[0]
    if not len(good):return None
    j=good[np.argmax(smooth[tuple(pos[good].T)])]
    return np.rint((pos[j]+neg[idx[j]])/2).astype(int)

class StageFinished(Exception):pass

def run(folder,sigma,dataset_id,stop_after='Save'):
    if stop_after not in {'Load','Align','Subtract','Fit','Save'}:raise ValueError('Invalid requested stage')
    folder=Path(folder);d=ds.dataset(dataset_id);calibrated=d.get('data_origin')=='rubin-dp1-reconstructed'
    report={'id':folder.name,'dataset_id':dataset_id,'label':folder.name+' · '+d['label'],'kind':'fits-exploratory','workflow':'fits-exploratory-v1','synthetic':False,'status':'running','started':time.time(),'kernel_sigma':sigma,'stages':[],'figures':[],'warnings':['PNG-derived FITS: display intensity only; no calibrated flux or variance.','xRep uses identical placeholder WCS grids. This reprojection does not measure or correct the true image alignment.','Dipole fitting is exploratory on an automatically selected residual pair; no planted source or ground truth exists.'],'captions':{'detector':'Full-resolution converted PNGs in float32 FITS IMAGE extensions.','alignment':'cuPhoton xRep reprojection using identical placeholder WCS; true image alignment is unverified.','subtraction':'cuPhoton xPois: science minus matched template. Top date overlay, gaps, clipped pixels and edges excluded from kernel fitting.','dipolefit':'cuPhoton xFit on a residual-selected candidate. Convergence does not establish a real moving source.'}}
    if calibrated:
        report.update(data_origin=d['data_origin'],flux_unit='nJy',template_reconstructed=True)
        report['warnings']=['Template reconstructed as visit minus supplied difference; not an independent subtraction validation.','Both inputs already share calibrated WCS; reprojection does not measure an independent astrometric alignment.','Reconstructed-template uncertainty is unavailable; kernel and dipole fits are unweighted.','Dipole fit convergence does not establish a moving source.']
        report['captions'].update(detector='Rubin visit and reconstructed template in nJy.',alignment='Shared calibrated Rubin WCS grid.',subtraction='Science minus matched reconstructed template; calibrated nJy units, unweighted fit.')
    report['requested_stage']=stop_after
    def save():ds.write_json(folder/'report.json',report)
    stage_clock=None
    def stage(name):
        nonlocal stage_clock
        stage_clock=time.monotonic()
        report['stages'].append({'name':name,'status':'running','started':time.time()});print(name,flush=True);save()
    def done():
        report['stages'][-1].update(status='complete',finished=time.time(),seconds=round(time.monotonic()-stage_clock,3));save()
    try:
        stage('Setup')
        if ds.checksum(NOTEBOOK)!=d['notebook_sha256']:raise ValueError('Notebook changed; review FITS workflow before running')
        paths=[ds.input_path(d,role,verify=True) for role in ('template','science')]
        report['input_checksums']={k:v['sha256'] for k,v in d['files'].items()};report['source_sha256']=ds.checksum(NOTEBOOK);report['worker_sha256']=ds.checksum(Path(__file__))
        render=notebook_renderers();panel=render['panel'];row=render['show_row'];p=folder/'previews';done()
        stage('Load');(images,)=batch_to_device(paths,hdu_indices=(1,));host=images.get()
        if host.ndim!=3 or host.shape[0]!=2:raise ValueError('Expected two matching 2D FITS images')
        shape=host.shape[1:];report['shape_yx']=list(shape);report['processing_exclusions']={'top_rows':int(d.get('exclude_top_rows',200)),'date_rectangle_xyxy':d.get('date_overlay_mask_xyxy'),'zeroed_pixels_excluded':True};report['backends']={'load':str(images.device)}
        if calibrated:report['processing_exclusions']={'mask_flags':list(BLOCKED),'finite_science_variance_required':True,'zeroed_pixels_excluded':False,'top_rows':0}
        row(panel(host[0],size=768),panel(host[1],size=768),path=p/'01_loaded_fits.png');report['figures'].append('01_loaded_fits.png');done()
        if stop_after=='Load':raise StageFinished()
        stage('Align');wcs=WCS(fits.getheader(paths[0],1))
        native,spec=build_stack_spec_from_fits(paths,hdu=1,grid=Grid.from_wcs(wcs),output_bbox=BBox(0,0,shape[1],shape[0]),interpolation='lanczos3',mapping_grid_step=16)
        aligned=reproject_stack(native,spec,backend='auto');reference,target=aligned.images
        reference=np.asarray(reference);target=np.asarray(target);report['backends']['align']=str(aligned.backend)
        if calibrated:valid=valid_pixels(paths,reference,target)
        else:
            valid=np.isfinite(reference)&np.isfinite(target)&(reference>.002)&(target>.002)&(reference<.995)&(target<.995)
            valid[:int(d.get('exclude_top_rows',200))]=False
        valid=ndimage.binary_erosion(valid,iterations=8)
        if valid.sum()<100:raise ValueError('Insufficient valid pixels for kernel fitting')
        report['registration']={'model':'placeholder WCS reprojection, not measured registration','wcs_calibrated':False,'display_correlation':float(np.corrcoef(reference[valid],target[valid])[0,1]),'valid_fraction':float(valid.mean())}
        if calibrated:report['registration'].update(model='Already shared calibrated WCS grid; no independent registration measured',wcs_calibrated=True,shared_wcs_verified=True)
        row(panel(reference,size=768),panel(target,size=768),path=p/'02_xrep_aligned.png');report['figures'].append('02_xrep_aligned.png');done()
        if stop_after=='Align':raise StageFinished()
        stage('Subtract');fit=solve_constant_kernel(np.nan_to_num(reference,nan=0,posinf=0,neginf=0) if calibrated else reference,np.nan_to_num(target,nan=0,posinf=0,neginf=0) if calibrated else target,[GaussianBasisComponent(sigma=sigma,degree=1)],kernel_shape=(15,15),background_degree=0,flux_conserve=True,fit_mask=valid,backend='auto')
        diff=np.asarray(fit.residual);report['backends']['subtract']=str(fit.backend)
        report['metrics']={'display_rms':float(np.sqrt(fit.chi2/fit.fit_pixel_count)),'kernel_sum':float(fit.kernel.sum()),'fit_pixels':int(fit.fit_pixel_count)}
        if calibrated:report['metrics']={'residual_rms_nJy':float(np.sqrt(np.mean(diff[valid]**2))),'kernel_sum':float(fit.kernel.sum()),'fit_pixels':int(fit.fit_pixel_count)}
        row(render['panel_kernel'](fit.kernel,size=768,zoom=30),panel(fit.matched,size=768),panel(diff,size=768,diverging=True),path=p/'03_subtraction.png');report['figures'].append('03_subtraction.png');done()
        if stop_after=='Subtract':raise StageFinished()
        stage('Fit');center=candidate_center(diff,valid);half=16;size=33
        if center is None:
            report['dipole']={'status':'skipped','reason':'No nearby opposite-sign residual pair passed the display-contrast heuristic'}
            skip_preview(p/'04_dipole.png',report['dipole']['reason'])
        else:
            cy,cx=map(int,center);stamp=diff[cy-half:cy+half+1,cx-half:cx+half+1]
            yp,xp=np.unravel_index(np.argmax(stamp),stamp.shape);yn,xn=np.unravel_index(np.argmin(stamp),stamp.shape)
            initial=np.array([[max(float(stamp.max()),1e-6),2.,2.,0.,xp-half,yp-half,xn-half,yn-half]])
            model=GaussianDipoleModel((size,size),dtype=np.float64);result=fit_dipoles(stamp[None],model=model,initial=initial,backend='auto')
            prediction=np.asarray(model.evaluate(result.parameters,mode='difference'))[0];residual=-np.asarray(result.residuals[0])
            if not np.isfinite(prediction).all() or not np.isfinite(residual).all():raise ValueError('Nonfinite dipole fit output')
            np.testing.assert_allclose(stamp-prediction,residual,atol=1e-6,rtol=1e-5)
            peak=max(float(np.max(np.abs(stamp))),1e-8);limit=max(float(np.max(np.abs(residual))),1e-8)
            report['backends']['fit']=str(result.backend)
            report['dipole']={'status':'fitted' if bool(result.converged[0]) else 'not converged','optimizer_converged':bool(result.converged[0]),'peak_residual_fraction':limit/peak,'stamp_origin_yx':[cy-half,cx-half],'parameters':dict(zip(model.parameter_names,result.parameters[0].tolist())),'alignment_verified':False}
            report['metrics'].update(converged=bool(result.converged[0]),residual_fraction=limit/peak)
            row(panel(stamp,diverging=True,limit=peak,label=f'Difference stamp\nrange: +/- {peak:.3g}'),panel(prediction,diverging=True,limit=peak,label=f'xFit model\nrange: +/- {peak:.3g}'),panel(residual,diverging=True,limit=limit,label=f'Fit residual (data - model)\npeak error: {limit/peak:.3%}'),render['residual_colorbar'](limit),path=p/'04_dipole.png')
            np.savez_compressed(folder/'products/dipole_fit.npz',candidate=stamp,model=prediction,residual=residual)
        report['figures'].append('04_dipole.png');done()
        if center is None:report['stages'][-1]['status']='skipped'
        stage('Save');np.savez_compressed(folder/'products/exploration.npz',reference=reference,aligned_science=target,matched_template=np.asarray(fit.matched),difference=diff,valid=valid,kernel=np.asarray(fit.kernel))
        ds.write_json(folder/'products/registration.json',report['registration']);done();report['status']='complete'
    except StageFinished:
        report['status']='complete'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc)
        if report['stages']:report['stages'][-1].update(status='failed',finished=time.time(),seconds=round(time.monotonic()-stage_clock,3))
        traceback.print_exc()
    report['finished']=time.time();save();print('Status:',report['status'],flush=True)
if __name__=='__main__':run(Path(sys.argv[1]),float(sys.argv[2]),sys.argv[3],sys.argv[4] if len(sys.argv)>4 else 'Save')
