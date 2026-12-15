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
        self.worker=Mock()
        self.state={"admitted":True,"ready":True}
        self.jobs=[{"id":"a","prompt":"synthetic"}]
    def run_case(self,det=lambda _:None,validate=lambda *_:True,cache=None):
        return accelerate(self.worker,self.jobs,lambda _:self.state["admitted"],validate,det,lambda:self.state["ready"],persistent_cache=cache)["results"][0]
    def test_revocation_in_deterministic(self):
        def det(_):
            self.state["admitted"]=False
            return {"answer":42}
        self.assertEqual(self.run_case(det=det)["status"],"BLOCKED")
        self.worker.call_local_model.assert_not_called()
    def test_revocation_during_cache_validation(self):
        cache=Mock();cache.get.return_value='{"answer":42}'
        def validate(*_):
            self.state["admitted"]=False
            return True
        r=self.run_case(validate=validate,cache=cache)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertNotIn("result",r)
        self.worker.call_local_model.assert_not_called()
    def test_resource_lost_during_cache_read(self):
        cache=Mock()
        def get(_):
            self.state["ready"]=False
            return None
        cache.get.side_effect=get
        self.assertEqual(self.run_case(cache=cache)["status"],"DEFERRED")
        self.worker.call_local_model.assert_not_called()
    def test_resource_lost_during_cache_write(self):
        cache=Mock();cache.get.return_value=None
        self.worker.call_local_model.return_value={"success":True,"response_text":"{}"}
        def put(*_):
            self.state["ready"]=False
            return True
        cache.put.side_effect=put
        r=self.run_case(cache=cache)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertNotIn("result",r)
        self.worker.call_local_model.assert_called_once()
