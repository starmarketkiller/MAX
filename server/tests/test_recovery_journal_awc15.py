import sys,tempfile,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from jarvis_v1.recovery_journal import recover_record
class Tests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
  self.root=Path(self.t.name);self.id='a'*32;self.path=self.root/(self.id+'.json')
  self.path.write_text(json.dumps(dict(execution_id=self.id,state='ACTIVE')))
  self.calls=[]
 def run_case(self,owner=True):
  state=dict(supervisor_state='DEAD',worker_state='DEAD',jail_absent=True,grant_absent=True,profile_absent_or_retained=True)
  return recover_record(self.root,self.id,attest_owner=lambda *a:owner,inspect=lambda r:state,cleanup=lambda r:self.calls.append(r))
 def test_persist(self):
  self.assertEqual(self.run_case()['state'],'DONE')
  self.assertEqual(json.loads(self.path.read_text())['state'],'DONE')
  self.assertEqual(self.run_case()['state'],'RECOVERY_BLOCKED')
  self.assertEqual(len(self.calls),1)
 def test_mismatch(self):
  self.path.write_text(json.dumps(dict(execution_id='b'*32,state='ACTIVE')))
  with self.assertRaises(ValueError):self.run_case()
  self.assertFalse(self.calls)
 def test_untrusted(self):
  self.assertEqual(self.run_case(False)['state'],'RECOVERY_BLOCKED')
  self.assertEqual(json.loads(self.path.read_text())['state'],'RECOVERY_BLOCKED')
  self.assertFalse(self.calls)
 def test_invalid_id(self):
  self.id='../outside'
  with self.assertRaises(ValueError):self.run_case()
  self.assertFalse(self.calls)
if __name__=='__main__':unittest.main(verbosity=2)
