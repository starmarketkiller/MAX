import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests'), _os.path.dirname(_SERVER)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import unittest,copy
from unittest.mock import patch
import test_knowledge_reuse_reviewed_reuse_03 as prior
from knowledge.evidence_engine import Builder
from jarvis_v1.knowledge_reuse.knowledge_gate import fingerprint
from jarvis_v1.knowledge_reuse.bound_knowledge import read_bound,assess_all
from jarvis_v1 import service_delegation as sd
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest

class Tests(unittest.TestCase):
    def setUp(self):
        self.b=prior.Tests();self.b.setUp();self.addCleanup(self.b.doCleanups)
        b=self.b;builder=Builder()
        self.c=builder.add("R10a","artifact_checksum_verified","artifact","fixture","fixture checksum","supported","strong","fixture","execution_integrity","artifact","fixture",source_checksum="a"*64)
        self.claims=[self.c];self.required={self.c["claim_id"]:fingerprint(self.c)}
        self.g=self.issue()
    def issue(self):
        b=self.b
        return sd.issue(b.store,b.owner,service_id="cache-destination",kinds=["reviewed-fixture:"+digest([b.src,b.receipt["receipt_digest"],"p",b.raw]),"knowledge-fixture:"+digest([b.src,"p",self.required])],ttl_s=30,queue=b.svc.queue,task_id=b.dest,claim_token=b.svc.queue.get(b.dest)["dispatch_claim"]["token"])
    def read(self):
        b=self.b
        return read_bound(b.svc,b.cache,b.store,self.g.secret,b.state,b.src,"p",required=self.required,load_claims=lambda:copy.deepcopy(self.claims))
    def test_allowed(self):self.assertEqual(self.read(),self.b.raw)
    def test_invalidated(self):
        self.c["evidence_status"]="invalidated";self.assertIsNone(self.read())
    def test_changed(self):
        self.c["evidence_links"][0]["source_checksum"]="b"*64;self.assertIsNone(self.read())
    def test_missing(self):
        self.claims=[];self.assertIsNone(self.read())
    def test_substitute_pins(self):
        self.c["evidence_links"][0]["source_checksum"]="b"*64
        self.required={self.c["claim_id"]:fingerprint(self.c)}
        self.assertIsNone(self.read())
    def test_missing_dependency_grant(self):
        self.g=self.b.g;self.assertIsNone(self.read())
    def test_change_during_read(self):
        original=self.b.cache.get
        def get(p):
            raw=original(p);self.c["evidence_status"]="invalidated";return raw
        with patch.object(self.b.cache,"get",side_effect=get):self.assertIsNone(self.read())
    def test_revoked(self):
        sd.revoke(self.b.store,self.b.owner,self.g.delegation_id);self.assertIsNone(self.read())
    def test_precedence(self):
        self.c["evidence_status"]="invalidated"
        self.assertEqual(assess_all(self.claims,{"missing":"a"*64,**self.required}),"BLOCKED")
