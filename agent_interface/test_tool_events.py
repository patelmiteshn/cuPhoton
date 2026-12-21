import unittest
from tool_events import safe,failed,timeline
class ToolEventsTests(unittest.TestCase):
 def test_receipts(self):
  events=[{'type':'tool_start','call_id':str(i),'name':'repeat','time':10+i,'arguments':{'x':i}} for i in range(2)]
  events += [{'type':'tool_complete','call_id':'0','name':'repeat','time':14,'status':'failed','result':{'error':'bad'}}]
  a,b=timeline(events,'complete');self.assertEqual(a['elapsed_seconds'],4);self.assertEqual(a['status'],'failed');self.assertEqual(b['status'],'interrupted');self.assertIsNone(b['elapsed_seconds'])
 def test_redaction(self):
  self.assertEqual(safe('{"api_key":"secret","nested":{"password":"value"}}'),{'api_key':'[redacted]','nested':{'password':'[redacted]'}})
  self.assertTrue(failed('{"isError":true}'));self.assertFalse(failed('{"ok":true}'))
 def test_legacy(self):
  result=timeline([{'type':'tool_start','name':'x','time':1},{'type':'tool_complete','name':'x','time':2}],'complete')
  self.assertEqual(len(result),1);self.assertEqual(result[0]['elapsed_seconds'],1)
