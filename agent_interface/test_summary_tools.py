import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import summary_tools as s
class SummaryTests(unittest.TestCase):
 def test_reject_paths_and_datasets(self):
  for value in ('../outside','a'*31,'A'*32):
   with self.assertRaises(ValueError):s.run_path(value)
  with self.assertRaises(ValueError):s.execute('summary','real-demo-003')
 def test_reuse_does_not_launch_or_mix_views(self):
  with tempfile.TemporaryDirectory() as root,patch.object(s,'RUNS',Path(root)),patch.object(s.subprocess,'Popen') as launch:
   folder=s.run_path('a'*32);folder.mkdir()
   s.write_report(folder,{'run_id':'a'*32,'status':'complete','analyses':{'objects_on_visit':{'status':'complete','url':'/tool-artifacts/a.png'},'overview':{'status':'complete'}}})
   result=s.generate_objects_on_visit(run_id='a'*32)
   self.assertEqual(list(result['analyses']),['objects_on_visit']);launch.assert_not_called()
 def test_pending_and_absent_are_not_success(self):
  self.assertIn('next_step',s.receipt('overview',{'status':'running'}))
  self.assertEqual(s.receipt('overview',{'status':'failed'})['analyses']['overview']['status'],'unavailable')
 def test_all_views_have_tools(self):
  self.assertEqual(len(s.NAMES),9)
  for name in s.NAMES:self.assertTrue(callable(getattr(s,name)))
if __name__=='__main__':unittest.main()

class DatasetIsolationTests(unittest.TestCase):
 def test_dataset_runs_are_separate(self):
  self.assertNotEqual(s.run_path('b'*32),s.run_path('b'*32,'real-demo-ia-002'))
 def test_unknown_dataset_rejected(self):
  with self.assertRaises(ValueError):s.validate_dataset('../outside')
 def test_sample2_results_do_not_fall_back_to_sample1(self):
  import rubin_data
  with tempfile.TemporaryDirectory() as root,patch.object(rubin_data,'DATA',Path(root)):
   result=rubin_data.catalog('real-demo-ia-002')
   self.assertFalse(result['ready']);self.assertEqual(result['counts'],{})
