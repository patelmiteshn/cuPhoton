import tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
import rubin_data as r
class RubinPathsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name);self.inputs=self.base/'inputs';self.outputs=self.base/'outputs';self.docs=self.base/'docs'
  for p in [self.inputs,self.outputs/'images',self.outputs/'xcans',self.docs]:p.mkdir(parents=True,exist_ok=True)
  for p in [self.inputs/'visit.fits',self.inputs/'template.fits',self.inputs/'difference.fits',self.outputs/'images/preview.png',self.outputs/'xcans/search.npy',self.docs/'README.md']:p.write_bytes(b'test')
  (self.inputs/'dataset.json').write_text('{}');(self.outputs/'counts.json').write_text('{}');(self.outputs/'xcans/metadata.json').write_text('[]')
  self.patch=patch.multiple(r,INPUT_ROOT=self.inputs,OUTPUT_ROOT=self.outputs,ROOT=self.docs);self.patch.start()
 def tearDown(self):self.patch.stop();self.temp.cleanup()
 def test_new_paths_and_old_download_aliases(self):
  self.assertEqual(r.asset('inputs/visit.fits'),self.inputs/'visit.fits');self.assertEqual(r.asset('source-fits/visit.fits'),self.inputs/'visit.fits');self.assertEqual(r.asset('xscan/search.npy'),self.outputs/'xcans/search.npy');self.assertEqual(r.asset('xcans/search.npy'),self.outputs/'xcans/search.npy');self.assertEqual(r.asset('images/preview.png'),self.outputs/'images/preview.png')
 def test_catalog_maps_all_groups(self):
  c=r.catalog();self.assertIn('inputs/visit.fits',c['assets']);self.assertIn('xcans/search.npy',c['assets']);self.assertEqual(c['dataset_id'],'real-demo-ia-001')
 def test_paths_cannot_escape(self):
  (self.outputs/'images/escape.png').symlink_to(self.docs/'README.md')
  for name in ['../server.py','/etc/passwd','inputs/../../etc/passwd','images/escape.png','xscan/../../server.py']:self.assertIsNone(r.asset(name))
