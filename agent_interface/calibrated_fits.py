"""Validation and conservative masks for an already shared Rubin FITS grid."""
import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
BLOCKED=('BAD','SAT','INTRP','CR','EDGE','NO_DATA','SUSPECT','STREAK','UNMASKEDNAN','SAT_TEMPLATE')
def valid_pixels(paths,reference,target):
    if reference.shape!=target.shape:raise ValueError('Calibrated pair dimensions differ')
    h,w=reference.shape;points=np.array([[0,0],[w-1,0],[0,h-1],[w-1,h-1],[w/2,h/2]])
    valid=np.isfinite(reference)&np.isfinite(target);world=None
    for index,path in enumerate(paths):
        with fits.open(path) as hdus:
            if hdus['IMAGE'].data.shape!=reference.shape:raise ValueError('Source grid dimensions differ')
            wcs=WCS(hdus['IMAGE'].header)
            if not wcs.has_celestial:raise ValueError('Calibrated pair requires celestial WCS')
            current=wcs.all_pix2world(points,0)
            if world is not None and not np.allclose(current,world,rtol=0,atol=1e-7):raise ValueError('Reconstructed pair must share the same calibrated WCS grid')
            world=current
            mask=hdus['MASK'].data
            blocked_bits=0
            for name in BLOCKED:
                bit=hdus['MASK'].header.get('MP_'+name)
                if bit is not None:blocked_bits |= 1<<bit
            if blocked_bits:valid &= (mask&blocked_bits)==0
            if index==1:
                variance=hdus['VARIANCE'].data;valid &= np.isfinite(variance)&(variance>0)
    return valid
