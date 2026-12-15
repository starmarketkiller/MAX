import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import tempfile,time,unittest
from unittest.mock import patch,Mock
from jarvis_v1.principal_admission import admit_from_session,AdmissionDenied
from jarvis_v1.cache_pilot.authenticated_candidate_cache import AuthenticatedCandidateCache
from jarvis_v1.cache_pilot.local_batch_acceleration_v2 import accelerate

def principal(user="alice",state=None,kinds=("coding_accelerator",)):
    state={} if state is None else state
    def decode(_):
        if state.get("revoked"):raise ValueError("revoked")
        return {"sub":user,"jti":"fixture-"+user,"exp":time.time()+300}
    return admit_from_session("synthetic",decode,kinds=kinds)

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=t.name
        self.gate=patch("jarvis_v1.cache_pilot.authenticated_candidate_cache.model_load_allowed",return_value=(True,"LEASE_FREE"))
        self.guard=self.gate.start();self.addCleanup(self.gate.stop)
    def cache(self,p):
        return AuthenticatedCandidateCache(self.root,principal=p,model_digest="a"*64,verifier_digest="b"*64,context_digest="c"*64)
    def test_owner_isolation_and_reopen(self):
        a=self.cache(principal());self.assertTrue(a.put("prompt","{}"))
        self.assertEqual(self.cache(principal()).get("prompt"),"{}")
        self.assertIsNone(self.cache(principal("bob")).get("prompt"))
    def test_denial(self):
        for p in (None,principal(kinds=("vault",))):
            with self.assertRaises(PermissionError):self.cache(p)
    def test_revocation(self):
        state={};c=self.cache(principal(state=state));c.put("p","{}")
        state["revoked"]=True
        with self.assertRaises(AdmissionDenied):c.get("p")
        with self.assertRaises(AdmissionDenied):c.put("p","{}")
    def test_resource_denial(self):
        c=self.cache(principal());c.put("p","{}")
        for reason in ("RESOURCE_LEASED","LEASE_DISABLED_BY_OPERATOR"):
            self.guard.return_value=(reason=="LEASE_DISABLED_BY_OPERATOR",reason)
            self.assertIsNone(c.get("p"));self.assertFalse(c.put("p","{}"))
    def test_resource_recheck_no_model_call(self):
        worker=Mock()
        gate=Mock(side_effect=[True,False])
        r=accelerate(worker,[{"id":"a","prompt":"p"}],lambda _:True,lambda *_:True,lambda _:None,gate)
        self.assertEqual(r["results"][0]["status"],"DEFERRED")
        worker.call_local_model.assert_not_called()
