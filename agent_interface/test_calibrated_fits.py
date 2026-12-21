import tempfile,unittest
from pathlib import Path
import numpy as np
from astropy.io import fits
from cuphoton.xrep import make_north_up_wcs
from calibrated_fits import valid_pixels
class CalibratedPairTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.paths=[Path(self.temp.name)/n for n in ['template.fits','science.fits']];self.a=np.ones((32,32),np.float32)*1000;self.a[10,10]=-5
  for i,p in enumerate(self.paths):
   h=make_north_up_wcs((53.,-28.),self.a.shape,.2).to_header();mask=np.zeros(self.a.shape,np.uint32);mask[4+i,4]=1<<(12 if i==0 else 3);mh=fits.Header();mh['MP_CR']=12 if i==0 else 3
   hdus=[fits.PrimaryHDU(),fits.ImageHDU(self.a,header=h,name='IMAGE'),fits.ImageHDU(mask,header=mh,name='MASK')]
   if i:hdus.append(fits.ImageHDU(np.ones(self.a.shape,np.float32),name='VARIANCE'))
   fits.HDUList(hdus).writeto(p)
 def tearDown(self):self.temp.cleanup()
 def test_units_masks_and_missing_template_variance(self):
  v=valid_pixels(self.paths,self.a,self.a);self.assertTrue(v[10,10]);self.assertTrue(v[15,15]);self.assertFalse(v[4,4]);self.assertFalse(v[5,4])
 def test_variance_and_nan_exclusions(self):
  with fits.open(self.paths[1],mode='update') as h:h['VARIANCE'].data[7,7]=0
  a=self.a.copy();a[8,8]=np.nan;v=valid_pixels(self.paths,a,self.a);self.assertFalse(v[7,7]);self.assertFalse(v[8,8])
 def test_wrong_grid_rejected(self):
  with fits.open(self.paths[1],mode='update') as h:h['IMAGE'].header['CRVAL1']=54.
  with self.assertRaises(ValueError):valid_pixels(self.paths,self.a,self.a)

 def test_combined_mask_flags_preserve_unblocked_bits(self):
  with fits.open(self.paths[0],mode='update') as h:
   h['MASK'].header['MP_BAD']=1
   h['MASK'].data[8,8]=(1<<1)|(1<<12)
   h['MASK'].data[9,9]=1<<1
   h['MASK'].data[11,11]=1<<7
  v=valid_pixels(self.paths,self.a,self.a)
  self.assertFalse(v[8,8]);self.assertFalse(v[9,9]);self.assertTrue(v[11,11])
