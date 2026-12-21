import unittest
from unittest.mock import patch
import comparison_tools as t
class ComparisonToolsTests(unittest.TestCase):
 def sample(self):
  return dict(id='run1',dataset_id='real-demo-003',status='complete',requested_stage='Load',stages=[{'name':'Load','status':'complete','seconds':.5}],figures=['detector.png'],warnings=['placeholder WCS'])
 def test_launch_and_receipt(self):
  with patch.object(t,'request',side_effect=[{'id':'run1'},[self.sample()]]) as call:
   r=t.detector();self.assertEqual(call.call_args_list[0].args[1]['stop_after'],'Load');self.assertEqual(r['stage_status'],'complete');self.assertEqual(r['preview_url'],'/runs/run1/figs/detector.png');self.assertEqual(r['warnings'],['placeholder WCS'])
 def test_inspect_does_not_execute(self):
  with patch.object(t,'request',return_value=[self.sample()]) as call:
   r=t.alignment(run_id='run1');self.assertEqual(r['stage_status'],'not_run');self.assertIsNone(r['preview_url']);call.assert_called_once_with('/api/runs')
 def test_wrong_dataset_and_unknown(self):
  with patch.object(t,'request',return_value=[self.sample()]):
   with self.assertRaises(ValueError):t.detector(dataset_id='other',run_id='run1')
   with self.assertRaises(ValueError):t.detector(run_id='missing')
 def test_failed_and_skipped(self):
  r=self.sample();r.update(status='failed',error='bad input');r['stages'][0]['status']='failed';self.assertEqual(t.receipt('detector',r)['stage_status'],'failed');self.assertIsNone(t.receipt('detector',r)['preview_url'])
  r.update(status='complete',stages=[{'name':'Fit','status':'skipped'}],figures=['a','b','c','skipped.png'],dipole={'status':'skipped'});self.assertEqual(t.receipt('dipole_fit',r)['stage_status'],'skipped')
 def test_invalid_stage_rejected(self):
  import server
  with patch.object(server.data_store,'dataset',return_value={'workflow':'synthetic-demo-v1'}):
   with self.assertRaises(ValueError):server.start_run(stop_after='Align')
