import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import unittest
from unittest.mock import Mock,patch
from jarvis_v1.cache_pilot.reserved_batch import reserved_resource_ready,run_reserved_batch

class Tests(unittest.TestCase):
    def setUp(self):
        p=patch("jarvis_v1.cache_pilot.reserved_batch.model_load_allowed",return_value=(True,"LEASE_HOLDER"))
        self.gate=p.start();self.addCleanup(p.stop)
        self.measure=Mock(return_value={"available_mib":8192,"commit_percent":70})
        self.worker=Mock()
        self.worker.call_local_model.return_value={"success":True,"response_text":"{}"}
    def run_case(self,det=lambda _:None,cache=None):
        return run_reserved_batch(self.worker,[{"id":"a","prompt":"synthetic"}],lambda _:True,lambda *_:True,det,self.measure,persistent_cache=cache)
    def test_requires_holder(self):
        for reason in ("LEASE_FREE","LEASE_STALE_OWNER_GONE_NOT_A_CONFIRMED_STOP","LEASE_DISABLED_BY_OPERATOR"):
            self.gate.return_value=(True,reason)
            self.assertFalse(reserved_resource_ready(self.measure))
        self.worker.call_local_model.assert_not_called()
    def test_ram_and_commit(self):
        for ram,commit in ((7000,92),(4096,70),(8192,float("nan")),(True,70),(8192,-1)):
            self.measure.return_value={"available_mib":ram,"commit_percent":commit}
            self.assertFalse(reserved_resource_ready(self.measure))
    def test_unknown_measurement(self):
        self.measure.return_value=None
        self.assertFalse(reserved_resource_ready(self.measure))
    def test_positive(self):
        self.assertEqual(self.run_case()["results"][0]["status"],"CANDIDATE")
        self.worker.call_local_model.assert_called_once()
    def test_lease_denial_even_cache_hit(self):
        self.gate.return_value=(False,"RESOURCE_LEASED")
        cache=Mock()
        self.assertEqual(self.run_case(cache=cache)["results"][0]["status"],"DEFERRED")
        cache.get.assert_not_called()
        self.worker.call_local_model.assert_not_called()
    def test_deterministic_without_lease(self):
        self.gate.return_value=(False,"RESOURCE_LEASED")
        self.assertEqual(self.run_case(det=lambda _:{"answer":42})["results"][0]["status"],"CANDIDATE")
        self.worker.call_local_model.assert_not_called()
    def test_lease_lost_before_call(self):
        self.gate.side_effect=[(True,"LEASE_HOLDER"),(False,"RESOURCE_LEASED")]
        self.assertEqual(self.run_case()["results"][0]["status"],"DEFERRED")
        self.worker.call_local_model.assert_not_called()
