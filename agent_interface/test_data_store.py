import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from astropy.io import fits
import data_store as store
import observations
import import_observations

class DataStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.base=self.root/'agent_interface';self.base.mkdir()
        self.patches=[patch.object(store,'DATA',self.root/'data'),patch.object(store,'BASE',self.base),patch.object(observations,'ROOT',None)]
        for p in self.patches:p.start()
        observations.CACHE.clear()
        self.source=self.root/'input.fits'
        fits.HDUList([fits.PrimaryHDU(),fits.ImageHDU(np.ones((4,4)),name='IMAGE'),fits.ImageHDU(np.zeros((4,4),dtype=np.int32),name='MASK'),fits.ImageHDU(np.ones((4,4)),name='VARIANCE')]).writeto(self.source)
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def test_import_is_versioned_and_inputs_are_reused(self):
        first=import_observations.import_all([self.source])[0]
        second=import_observations.import_all([self.source])[0]
        self.assertNotEqual(first,second);self.assertEqual(len(store.datasets()),1)
        self.assertEqual(len(store.reports()),2)
        d=store.datasets()[0];original=store.input_path(d,'original',verify=True)
        self.assertEqual(original.read_bytes(),self.source.read_bytes())
        for rid in [first,second]:
            folder=store.run_folder(rid)
            self.assertTrue((folder/'previews/image.png').is_file())
            self.assertTrue((folder/'products').is_dir())
            self.assertTrue((folder/'fits/input.fits').is_symlink())
            self.assertEqual((folder/'fits/input.fits').resolve(),original)
            self.assertEqual(store.resolve_download('/runs/'+rid+'/figs/image.png'),folder/'previews/image.png')
            self.assertEqual(store.resolve_download('/runs/'+rid+'/fits/input.fits'),original)
            self.assertTrue((self.base/'runs'/rid).is_symlink())
    def test_unknown_and_traversal_paths_are_rejected(self):
        rid=import_observations.import_all([self.source])[0]
        for suffix in ['../report.json','figs/../../dataset.json','%2e%2e/report.json','fits/../../../../etc/passwd','previews/x.py']:
            self.assertIsNone(store.resolve_download('/runs/'+rid+'/'+suffix))
        self.assertIsNone(store.resolve_download('/runs/not-a-run/report.json'))
        outside=self.root/'secret.png';outside.write_bytes(b'secret')
        (store.run_folder(rid)/'previews/escape.png').symlink_to(outside)
        self.assertIsNone(store.resolve_download('/runs/'+rid+'/figs/escape.png'))
    def test_input_integrity_and_task_validation(self):
        d=store.register_observation(self.source)
        with self.assertRaises(ValueError):store.create_run(d,'comparison')
        p=store.input_path(d,'original');p.chmod(0o644);p.write_bytes(b'changed')
        with self.assertRaises(ValueError):store.input_path(d,'original',verify=True)
    def test_historical_download_uses_run_input_snapshot(self):
        rid=import_observations.import_all([self.source])[0]
        d=store.datasets()[0];original=store.input_path(d,'original')
        replacement=original.parent/'replacement.fits';replacement.write_bytes(original.read_bytes())
        d['files']['original']['path']=replacement.relative_to(store.DATA).as_posix()
        store.write_json(original.parent/'dataset.json',d)
        self.assertEqual(store.resolve_download('/runs/'+rid+'/fits/input.fits'),original)

    def test_explicit_missing_plane_is_not_invented(self):
        d=store.register_observation(self.source)
        with self.assertRaises(ValueError):observations.preview(d['id'],'NOT_A_PLANE')

if __name__=='__main__':unittest.main()
