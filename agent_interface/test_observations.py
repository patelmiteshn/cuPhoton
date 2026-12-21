import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from astropy.io import fits
from PIL import Image
import observations

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.patch=patch.object(observations,'ROOT',self.root);self.patch.start()
        observations.CACHE.clear()
        fits.HDUList([fits.PrimaryHDU(),
            fits.ImageHDU(np.array([[-2.,0.,2.],[np.nan,1.,-1.]]),name='IMAGE'),
            fits.ImageHDU(np.array([[0,1,2],[4,0,0]],dtype=np.int32),name='MASK'),
            fits.ImageHDU(np.ones((2,3)),name='VARIANCE')]).writeto(self.root/'test.fits')
    def tearDown(self):
        self.patch.stop();self.tmp.cleanup()
    def test_catalog_and_all_planes(self):
        item=observations.catalog()[0]
        self.assertEqual([p['name'] for p in item['planes']],list(observations.PLANES))
        for plane in observations.PLANES:
            im=Image.open(io.BytesIO(observations.preview(item['id'],plane)))
            self.assertEqual(im.size,(3,2))
    def test_image_sign_and_origin(self):
        key=observations.catalog()[0]['id']
        a=np.array(Image.open(io.BytesIO(observations.preview(key,'IMAGE'))))
        self.assertGreater(a[1,0,2],a[1,0,0])
        self.assertGreater(a[1,2,0],a[1,2,2])
        self.assertEqual(tuple(a[0,0]),(90,90,90))
    def test_rejects_paths_and_unknown_planes(self):
        with self.assertRaises(ValueError):observations.source('../test.fits')
        with self.assertRaises(ValueError):observations.preview(observations.catalog()[0]['id'],'PRIMARY')
    def test_import_into_experiment_store(self):
        import import_observations
        import json
        import data_store
        base=self.root/'dashboard';base.mkdir()
        with patch.object(data_store,'DATA',self.root/'data'),patch.object(data_store,'BASE',base),patch.object(observations,'ROOT',None):
            ids=import_observations.import_all([self.root/'test.fits'])
            second=import_observations.import_all([self.root/'test.fits'])
            self.assertNotEqual(second,ids)
            folder=data_store.run_folder(ids[0])
        self.assertEqual((folder/'fits'/'test.fits').read_bytes(),(self.root/'test.fits').read_bytes())
        report=json.loads((folder/'report.json').read_text())
        self.assertFalse(report['synthetic'])
        self.assertEqual(report['kind'],'observation')
        self.assertNotIn('metrics',report)
        self.assertTrue(all((folder/'figs'/f).exists() for f in report['figures']))

    def test_external_symlink_excluded(self):
        (self.root/'outside.fits').symlink_to('/etc/passwd')
        self.assertEqual(len(observations.catalog()),1)

if __name__=='__main__':unittest.main()
