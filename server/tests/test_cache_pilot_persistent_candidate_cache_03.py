import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from jarvis_v1.cache_pilot.persistent_candidate_cache import PersistentCandidateCache
from jarvis_v1.cache_pilot.local_batch_acceleration_v2 import accelerate

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.now=1000
        self.w=Mock()
        self.w.call_local_model.return_value={"success":True,"response_text":"{\"answer\":42}"}
    def cache(self,**kw):
        opts=dict(scope="synthetic",model_digest="a"*64,verifier_digest="b"*64,context_digest="c"*64,ttl=60,clock=lambda:self.now)
        opts.update(kw)
        return PersistentCandidateCache(self.root,**opts)
    def run_batch(self,c,admit=lambda _:True,validate=lambda _,v:v=={"answer":42}):
        return accelerate(self.w,[{"id":"a","prompt":"same"}],admit,validate,lambda _:None,lambda:True,persistent_cache=c)
    def test_reopen(self):
        self.run_batch(self.cache());r=self.run_batch(self.cache())
        self.assertEqual(self.w.call_local_model.call_count,1)
        self.assertEqual(r["metrics"]["reused_candidates"],1)
    def test_scope_and_pins(self):
        self.run_batch(self.cache())
        for kw in (dict(scope="other"),dict(model_digest="d"*64),dict(verifier_digest="d"*64),dict(context_digest="d"*64)):
            self.run_batch(self.cache(**kw))
        self.assertEqual(self.w.call_local_model.call_count,5)
    def test_expiry(self):
        self.run_batch(self.cache());self.now+=61;self.run_batch(self.cache())
        self.assertEqual(self.w.call_local_model.call_count,2)
    def test_denial_and_revalidation(self):
        self.run_batch(self.cache())
        self.assertEqual(self.run_batch(self.cache(),admit=lambda _:False)["results"][0]["status"],"BLOCKED")
        self.assertEqual(self.run_batch(self.cache(),validate=lambda *_:False)["results"][0]["status"],"REVIEW_REQUIRED")
        self.assertEqual(self.w.call_local_model.call_count,1)
    def test_invalid_not_cached(self):
        self.run_batch(self.cache(),validate=lambda *_:False)
        self.assertEqual(list(self.root.glob("*.json")),[])
    def test_tamper(self):
        self.run_batch(self.cache());p=next(self.root.glob("*.json"))
        r=json.loads(p.read_bytes());r["raw"]="{}";p.write_text(json.dumps(r))
        self.run_batch(self.cache());self.assertEqual(self.w.call_local_model.call_count,2)
    def test_limit(self):
        c=self.cache(max_entries=2)
        for i in range(3):self.assertTrue(c.put(str(i),"{}"))
        self.assertEqual(len(list(self.root.glob("*.json"))),2)
