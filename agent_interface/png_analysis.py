"""Bounded CPU exploration of rendered PNGs, not calibrated detector data."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage, signal, optimize, spatial
MAX_SIDE=1200

def load_png(path,crop=None):
    with Image.open(path) as im:
        if im.format!='PNG' or im.width*im.height>50_000_000:raise ValueError('Expected PNG with at most 50 million pixels')
        size=im.size
        if crop is not None:
            if len(crop)!=4 or not (0<=crop[0]<crop[2]<=im.width and 0<=crop[1]<crop[3]<=im.height):raise ValueError('Invalid plot crop')
            im=im.crop(crop)
        rgb=im.convert('RGBA');rgb.thumbnail((MAX_SIDE,MAX_SIDE),Image.Resampling.LANCZOS)
        a=np.asarray(rgb,dtype=np.float32)/255
    gray=a[...,:3]@np.array([.2126,.7152,.0722],dtype=np.float32)
    valid=(a[...,3]>.99)&np.isfinite(gray)
    return gray,valid,{'original_size_wh':list(size),'crop_xyxy':crop or [0,0,*size],'working_shape_yx':list(gray.shape),'units':'normalized PNG display luminance [0,1]'}

def normalize_bright(a,valid,threshold):
    if not 0 <= threshold < 1:raise ValueError('Brightness threshold must be in [0,1)')
    good=valid & np.isfinite(a)
    if not good.any():raise ValueError('No valid pixels for normalization')
    low=float(a[good].min());high=float(a[good].max())
    if high<=low:raise ValueError('Cannot normalize a constant image')
    normalized=np.zeros_like(a);normalized[good]=(a[good]-low)/(high-low)
    keep=good & (normalized>threshold)
    result=np.where(keep,normalized,0)
    return result,{'normalization':'per-image min-max after crop and downsampling','input_min':low,'input_max':high,'threshold_strictly_above':threshold,'retained_pixels':int(keep.sum()),'retained_fraction':float(keep.sum()/good.sum()),'below_threshold':'zeroed, not treated as missing geometry'}

def features(a,valid,mosaic_grid=None,thresholded=False):
    valid=valid.copy()
    if not thresholded:valid &= ~ndimage.binary_dilation((a>.8)|(a<.002),iterations=8)
    h,w=a.shape
    if mosaic_grid:
        for y in np.linspace(0,h-1,mosaic_grid+1).astype(int):valid[max(0,y-12):y+13]=False
        for x in np.linspace(0,w-1,mosaic_grid+1).astype(int):valid[:,max(0,x-12):x+13]=False
    valid[:12]=False;valid[-12:]=False;valid[:,:12]=False;valid[:,-12:]=False
    b=ndimage.gaussian_filter(a,1)-ndimage.gaussian_filter(a,6)
    yy,xx=np.where((b==ndimage.maximum_filter(b,size=9))&(b>.025)&valid)
    order=np.argsort(b[yy,xx])[-1000:];points=np.column_stack([yy[order],xx[order]]).astype(float)
    for i,(y,x) in enumerate(points.astype(int)):
        stamp=np.maximum(b[y-3:y+4,x-3:x+4],0)
        if stamp.sum()>0:
            cy,cx=ndimage.center_of_mass(stamp);points[i]=[y-3+cy,x-3+cx]
    return points,valid

def register(reference,science,valid_reference,valid_science,mosaic_grid=None,thresholded=False):
    if reference.shape!=science.shape:raise ValueError('Cropped PNG dimensions must match')
    rp,rm=features(reference,valid_reference,mosaic_grid,thresholded);sp,sm=features(science,valid_science,mosaic_grid,thresholded)
    if min(len(rp),len(sp))<12:raise ValueError('Insufficient unsaturated image features for registration')
    maps=[]
    for points in (rp,sp):
        a=np.zeros(reference.shape,np.float32);p=np.rint(points).astype(int);a[p[:,0],p[:,1]]=1;maps.append(ndimage.gaussian_filter(a,1))
    corr=signal.fftconvolve(maps[0],maps[1][::-1,::-1],mode='full')
    y,x=np.unravel_index(np.argmax(corr),corr.shape);shift=np.array([y-science.shape[0]+1,x-science.shape[1]+1],float)
    distance,idx=spatial.cKDTree(rp).query(sp+shift);good=distance<5
    src=sp[good];dst=rp[idx[good]]
    _,unique=np.unique(idx[good],return_index=True);src=src[unique];dst=dst[unique]
    if len(src)<12:raise ValueError('No reliable matching feature set')
    design=np.column_stack([src,np.ones(len(src))]);keep=np.ones(len(src),bool)
    for _ in range(5):
        coeff=np.linalg.lstsq(design[keep],dst[keep],rcond=None)[0];error=np.linalg.norm(design@coeff-dst,axis=1)
        keep=error<min(3,max(.8,float(np.median(error[keep])*2.5)))
        if keep.sum()<12:raise ValueError('Too few consistent affine matches')
    coeff=np.linalg.lstsq(design[keep],dst[keep],rcond=None)[0];matrix=coeff[:2].T;offset=coeff[2]
    scales=np.linalg.svd(matrix,compute_uv=False)
    if np.linalg.det(matrix)<=0 or np.any(scales<.95) or np.any(scales>1.05):raise ValueError('Unsupported large scale/shear transform')
    inv=np.linalg.inv(matrix);off=-inv@offset
    aligned=ndimage.affine_transform(science,inv,offset=off,output_shape=reference.shape,order=1,mode='constant',cval=0,prefilter=False)
    aligned_mask=ndimage.affine_transform(sm.astype(np.uint8),inv,offset=off,output_shape=reference.shape,order=0,mode='constant',cval=0)>0
    valid=rm&aligned_mask
    if valid.mean()<.15:raise ValueError('Less than 15% valid image overlap')
    ncc=float(np.corrcoef(reference[valid],aligned[valid])[0,1]);errors=np.linalg.norm(design[keep]@coeff-dst[keep],axis=1)
    info={'model':'global affine from star-like PNG features','coarse_shift_dy_dx':shift.tolist(),'science_to_template_matrix_yx':matrix.tolist(),'science_to_template_offset_yx':offset.tolist(),'reference_feature_count':len(rp),'science_feature_count':len(sp),'inlier_matches':int(keep.sum()),'median_match_error_working_px':float(np.median(errors)),'valid_overlap_fraction':float(valid.mean()),'display_correlation':ncc,'fit_eligible':bool(keep.sum()>=20 and np.median(errors)<1.5 and ncc>=.5),'note':'Montage seams, rendering, clipping and local distortions may leave structured residuals. This is not WCS registration.'}
    return aligned,valid,info

def subtract(reference,aligned,valid,sigma=0):
    if not np.isfinite(sigma) or not 0<=sigma<=3:raise ValueError('Blur must be 0 to 3 working pixels')
    reference=ndimage.gaussian_filter(reference,sigma) if sigma else reference
    valid=ndimage.binary_erosion(valid,iterations=max(2,int(np.ceil(3*sigma))))
    x=reference[valid];y=aligned[valid]
    if len(x)<100:raise ValueError('Too little overlap for subtraction')
    step=max(1,len(x)//30000)
    result=optimize.least_squares(lambda p:p[0]*x[::step]+p[1]-y[::step],[1,0],bounds=([.1,-1],[10,1]),loss='soft_l1',f_scale=.02,max_nfev=60)
    difference=aligned-(result.x[0]*reference+result.x[1])
    values=difference[valid];scatter=max(1e-6,float(1.4826*np.median(np.abs(values-np.median(values)))))
    return difference,valid,{'display_rms':float(np.sqrt(np.mean(values**2))),'display_gain':float(result.x[0]),'display_offset':float(result.x[1]),'robust_display_scatter':scatter,'brightness_optimizer_converged':bool(result.success),'blur_sigma_working_px':sigma}

def fit_dipole(difference,valid,registration,scatter,force=False):
    if not registration['fit_eligible'] and not force:return {'status':'skipped','reason':'Global alignment quality is too weak for a meaningful dipole fit'},None
    mask=ndimage.binary_erosion(valid,iterations=18);smooth=ndimage.gaussian_filter(difference,1)
    pos=np.argwhere(mask&(smooth==ndimage.maximum_filter(smooth,7))&(smooth>6*scatter))
    neg=np.argwhere(mask&(smooth==ndimage.minimum_filter(smooth,7))&(smooth<-6*scatter))
    if not len(pos) or not len(neg):return {'status':'skipped','reason':'No paired positive/negative display-contrast candidate'},None
    pos=pos[np.argsort(smooth[tuple(pos.T)])[-100:]];dist,idx=spatial.cKDTree(neg).query(pos)
    good=np.where((dist>=3)&(dist<=14))[0]
    if not len(good):return {'status':'skipped','reason':'No nearby opposite-sign candidate'},None
    j=good[np.argmax(smooth[tuple(pos[good].T)])];p=pos[j];n=neg[idx[j]];center=np.rint((p+n)/2).astype(int);origin=center-16
    stamp=difference[origin[0]:origin[0]+33,origin[1]:origin[1]+33];yy,xx=np.indices(stamp.shape);p=p-origin;n=n-origin
    def model(v):
        amp,py,px,ny,nx,width,bg=v
        return amp*(np.exp(-((yy-py)**2+(xx-px)**2)/(2*width**2))-np.exp(-((yy-ny)**2+(xx-nx)**2)/(2*width**2)))+bg
    result=optimize.least_squares(lambda v:(model(v)-stamp).ravel(),[max(.001,float(stamp.max())),*p,*n,2,0],bounds=([0,0,0,0,0,.5,-1],[2,32,32,32,32,8,1]),loss='soft_l1',f_scale=scatter,max_nfev=300)
    prediction=model(result.x)
    return {'status':'fitted' if result.success else 'not converged','optimizer_converged':bool(result.success),'parameters_amp_py_px_ny_nx_width_bg':result.x.tolist(),'stamp_origin_yx':origin.tolist(),'peak_residual_fraction':float(np.max(np.abs(stamp-prediction))/max(1e-9,np.max(np.abs(stamp)))),'note':'Heuristic display-contrast candidate, not a calibrated detection or evidence of motion.'},(stamp,prediction,stamp-prediction)

def preview(path,panels,note,valid=None,signed=False):
    black,white=.03,.60  # Shared display-only levels; never modify input arrays.
    width=1500;cell=width//len(panels);canvas=Image.new('RGB',(width,650),'#111827');draw=ImageDraw.Draw(canvas)
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',19)
    scale=max([float(np.percentile(np.abs(a[valid] if valid is not None else a),99)) for _,a in panels]+[.001]) if signed else 1
    for i,(label,a) in enumerate(panels):
        if signed:
            v=np.clip(a/scale,-1,1);rgb=np.stack([np.maximum(v,0),np.zeros_like(v),np.maximum(-v,0)],-1)
        else:rgb=np.repeat(np.clip((a-black)/(white-black),0,1)[...,None],3,axis=-1)
        if valid is not None:rgb[~valid]=.18
        im=Image.fromarray((rgb*255).astype('uint8'));im.thumbnail((cell-20,540))
        canvas.paste(im,(i*cell+(cell-im.width)//2,45+(540-im.height)//2));draw.text((i*cell+15,12),label,font=font,fill='white')
    draw.text((15,600),note,font=font,fill='#facc15')
    if signed:draw.text((15,625),f'Color range: -{scale:.4g} (blue) to +{scale:.4g} (red); clipped outside range',font=font,fill='#cbd5e1')
    if not signed:draw.text((15,625),f"Display only: black {black:.2f} / white {white:.2f} (shared range)",font=font,fill="#cbd5e1")
    canvas.save(path)

def skip_preview(path,reason):
    im=Image.new('RGB',(1500,650),'#111827');draw=ImageDraw.Draw(im);font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',24)
    draw.text((60,240),'Dipole fit skipped',font=font,fill='white');draw.text((60,290),reason,font=font,fill='#facc15');im.save(path)
