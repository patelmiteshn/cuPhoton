import unittest,tempfile
from pathlib import Path
import numpy as np
from scipy import ndimage
from PIL import Image
from png_analysis import load_png,register,subtract,fit_dipole

class PNGTests(unittest.TestCase):
    def test_known_translation(self):
        rng=np.random.default_rng(42);a=np.zeros((300,300))
        p=rng.integers(30,270,(100,2));a[p[:,0],p[:,1]]=rng.uniform(3,7,100)
        a=.1+ndimage.gaussian_filter(a,1.5)
        science=ndimage.shift(a,(8,-11),order=1,cval=.1);mask=np.ones(a.shape,bool)
        aligned,valid,reg=register(a,science,mask,mask)
        np.testing.assert_allclose(reg['science_to_template_offset_yx'],[-8,11],atol=.15)
        self.assertGreater(reg['display_correlation'],.99);self.assertTrue(reg['fit_eligible'])
        diff,valid,m=subtract(a,aligned,valid,0);self.assertLess(m['display_rms'],1e-3)
    def test_brightness_adjustment(self):
        rng=np.random.default_rng(3);a=rng.uniform(.1,.4,(100,100));b=1.4*a+.03
        diff,valid,m=subtract(a,b,np.ones(a.shape,bool),0)
        self.assertAlmostEqual(m['display_gain'],1.4,places=4);self.assertLess(m['display_rms'],1e-6)
    def test_fit_and_skip(self):
        y,x=np.indices((100,100));a=.3*(np.exp(-((y-48)**2+(x-45)**2)/8)-np.exp(-((y-52)**2+(x-53)**2)/8))
        result,stamp=fit_dipole(a,np.ones(a.shape,bool),{'fit_eligible':True},.001)
        self.assertEqual(result['status'],'fitted');self.assertLess(result['peak_residual_fraction'],.01)
        result,stamp=fit_dipole(a,np.ones(a.shape,bool),{'fit_eligible':False},.001)
        self.assertEqual(result['status'],'skipped');self.assertIsNone(stamp)
        result,stamp=fit_dipole(a,np.ones(a.shape,bool),{'fit_eligible':False},.001,force=True)
        self.assertEqual(result['status'],'fitted');self.assertIsNotNone(stamp)
        self.assertLess(result['peak_residual_fraction'],.01)
    def test_flat_input_rejected(self):
        a=np.full((100,100),.2);v=np.ones(a.shape,bool)
        with self.assertRaisesRegex(ValueError,'Insufficient'):register(a,a,v,v)
    def test_crop_and_alpha(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.png';a=np.full((40,40,4),100,dtype=np.uint8);a[...,3]=255;a[:10,:,3]=0;Image.fromarray(a).save(p)
            gray,valid,info=load_png(p,[0,0,20,20]);self.assertEqual(gray.shape,(20,20));self.assertFalse(valid[0,0]);self.assertTrue(valid[-1,0])
            with self.assertRaises(ValueError):load_png(p,[0,0,100,20])
    def test_normalize_and_strict_threshold(self):
        from png_analysis import normalize_bright
        a=np.array([[2.,4.,6.],[8.,10.,12.]])
        original=a.copy();out,info=normalize_bright(a,np.ones(a.shape,bool),.5)
        np.testing.assert_allclose(out,[[0,0,0],[.6,.8,1.]])
        np.testing.assert_array_equal(a,original)
        out,_=normalize_bright(np.array([[0.,.5,1.]]),np.ones((1,3),bool),.5)
        np.testing.assert_array_equal(out,[[0,0,1]])
        with self.assertRaises(ValueError):normalize_bright(np.ones((2,2)),np.ones((2,2),bool),.5)

    def test_sigma_validation(self):
        for sigma in [-1,4,float('nan')]:
            with self.assertRaises(ValueError):subtract(np.ones((20,20)),np.ones((20,20)),np.ones((20,20),bool),sigma)
if __name__=='__main__':unittest.main()
