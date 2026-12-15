import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests'), _os.path.dirname(_SERVER)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import unittest
from unittest.mock import patch
import test_openjarvis_pilot_bound_tool_02 as test_bound_tool
from jarvis_v1 import service_delegation as sd,principal_admission as pa
from jarvis_v1.operational_cycle import _manifest
from jarvis_v1.cache_pilot.authenticated_candidate_cache import AuthenticatedCandidateCache
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest
from jarvis_v1.knowledge_reuse.reuse_gate import read_candidate
import time

class Tests(unittest.TestCase):
    def setUp(self):
        self.b=test_bound_tool.Tests();self.b.setUp();self.addCleanup(self.b.doCleanups)
        b=self.b;self.q=b.base.o.queue;self.store=b.base.store;self.owner=b.base.owner
        m=_manifest(dict(task_id="TASK_CACHE_DEST",title="cache",objective="fixture",fixture="fixture.txt",mission_id="ACE"))
        m.update(created_by=self.owner.subject,tenant_id=self.owner.tenant_id)
        self.tid,_=b.base.o.submit_idempotent(m,idempotency_scope="ace-cache",idempotency_key="dest")
        rec=self.q.claim_next("ace-cache");self.token=rec["dispatch_claim"]["token"]
        self.kind="cache-fixture:"+digest(["p","{}"])
        self.s=self.issue("cache-source",b.base.tid,b.base.token)
        self.d=self.issue("cache-destination",self.tid,self.token)
        p=pa.admit_from_session("synthetic",lambda _:{"sub":pa.configured_owner_user(),"jti":"cache","exp":time.time()+300},kinds=["coding_accelerator"])
        self.cache=AuthenticatedCandidateCache(b.root/"cache",principal=p,model_digest="a"*64,verifier_digest="b"*64,context_digest="c"*64)
        g=patch("jarvis_v1.cache_pilot.authenticated_candidate_cache.model_load_allowed",return_value=(True,"LEASE_FREE"));g.start();self.addCleanup(g.stop)
        self.assertTrue(self.cache.put("p","{}"))
    def issue(self,service,tid,token,kind=None):
        return sd.issue(self.store,self.owner,service_id=service,kinds=[kind or self.kind],ttl_s=30,queue=self.q,task_id=tid,claim_token=token)
    def read(self):
        return read_candidate(self.cache,self.q,self.store,self.s.secret,self.d.secret,self.b.state,prompt="p",expected_raw="{}")
    def test_allowed(self):self.assertEqual(self.read(),"{}")
    def test_source_revoked(self):
        sd.revoke(self.store,self.owner,self.s.delegation_id);self.assertIsNone(self.read())
    def test_destination_revoked(self):
        sd.revoke(self.store,self.owner,self.d.delegation_id);self.assertIsNone(self.read())
    def test_wrong_grant(self):
        self.d=self.issue("cache-destination",self.tid,self.token,"collaboration");self.assertIsNone(self.read())
    def test_wrong_role(self):
        self.d=self.issue("cache-source",self.tid,self.token);self.assertIsNone(self.read())
    def test_changed_content(self):
        self.cache.put("p","changed");self.assertIsNone(self.read())
    def test_revoke_during_read(self):
        original=self.cache.get
        def get(p):
            raw=original(p);sd.revoke(self.store,self.owner,self.d.delegation_id);return raw
        with patch.object(self.cache,"get",side_effect=get):self.assertIsNone(self.read())
    def test_stop(self):
        self.b.state.change(self.owner,"STOP",2);self.assertIsNone(self.read())
    def test_released_claim(self):
        self.q.release_claim(self.tid,self.token);self.assertIsNone(self.read())
