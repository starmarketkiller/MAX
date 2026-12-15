import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import unittest
from unittest.mock import Mock
from jarvis_v1.cache_pilot.local_batch_acceleration_v2 import accelerate
class Tests(unittest.TestCase):
    def setUp(self):
        self.w=Mock();self.w.call_local_model.return_value={"success":True,"response_text":"{\"answer\":42}"}
        self.jobs=[{"id":"a","prompt":"same"},{"id":"b","prompt":"same"},{"id":"c","prompt":"same"}]
    def run_case(self,ready=True,admit=lambda _:True,det=lambda j:{"answer":42} if j["id"]=="a" else None):
        return accelerate(self.w,self.jobs,admit,lambda i,v:v=={"answer":42},det,lambda:ready)
    def test_combined(self):
        r=self.run_case();self.assertEqual(r["metrics"],dict(total=3,model_calls=1,deterministic_candidates=1,reused_candidates=1,deferred=0))
    def test_resource_block(self):
        r=self.run_case(False);self.assertEqual(r["metrics"]["deferred"],2);self.w.call_local_model.assert_not_called()
    def test_admission(self):
        d=Mock(return_value=None);self.run_case(False,lambda _:False,d);d.assert_not_called()
    def test_invalid_deterministic(self):
        r=self.run_case(False,det=lambda j:{"bad":1});self.assertTrue(all(x["status"]=="REVIEW_REQUIRED" for x in r["results"]))
    def test_failure_retains_pending(self):
        self.w.call_local_model.return_value={"success":False}
        r=self.run_case();self.assertEqual([x["status"] for x in r["results"]],["CANDIDATE","LOCAL_FAILED","DEFERRED"])
    def test_duplicate_ids(self):
        self.jobs[1]["id"]="a"
        with self.assertRaises(ValueError):self.run_case()
        self.w.call_local_model.assert_not_called()
