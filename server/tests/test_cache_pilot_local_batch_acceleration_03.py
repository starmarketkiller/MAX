import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import unittest
from unittest.mock import Mock
from jarvis_v1.cache_pilot.local_batch_acceleration import run_batch
class Tests(unittest.TestCase):
    def setUp(self):
        self.w=Mock();self.w.call_local_model.return_value={"success":True,"response_text":"{\"answer\":42}"}
    def run_jobs(self,jobs,admit=lambda _:True,validate=lambda _,v:v=={"answer":42}):
        return run_batch(self.w,jobs,admit,validate)
    def test_dedup(self):
        r=self.run_jobs([{"id":"a","prompt":"same"},{"id":"b","prompt":"same"}])
        self.assertEqual(self.w.call_local_model.call_count,1);self.assertFalse(r[1]["model_called"])
    def test_admit_first(self):
        self.assertEqual(self.run_jobs([{"id":"a"}],lambda _:False)[0]["status"],"BLOCKED");self.w.call_local_model.assert_not_called()
    def test_per_job_validation(self):
        r=self.run_jobs([{"id":"a","prompt":"same"},{"id":"b","prompt":"same"}],validate=lambda i,v:i=="a")
        self.assertEqual(r[1]["status"],"REVIEW_REQUIRED")
    def test_fail_stops(self):
        self.w.call_local_model.return_value={"success":False}
        self.assertEqual(len(self.run_jobs([{"id":"a","prompt":"one"},{"id":"b","prompt":"two"}])),1)
    def test_invalid_json(self):
        self.w.call_local_model.return_value={"success":True,"response_text":"bad"}
        self.assertEqual(self.run_jobs([{"id":"a","prompt":"one"}])[0]["status"],"REVIEW_REQUIRED")
    def test_prompt_limit(self):
        self.assertEqual(self.run_jobs([{"id":"a","prompt":"a"*6001}])[0]["status"],"BLOCKED")
    def test_options(self):
        self.run_jobs([{"id":"a","prompt":"one"}]);self.assertEqual(self.w.call_local_model.call_args.kwargs["num_ctx"],2048)
