import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests'), _os.path.dirname(_SERVER)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from test_research_review_01 import make_world,session,manifest
from jarvis_v1 import research_review as rr,principal_admission as pa,service_delegation as sd
from jarvis_v1.cache_pilot.authenticated_candidate_cache import AuthenticatedCandidateCache
from jarvis_v1.cache_pilot.persistent_candidate_cache import canonical,digest
from jarvis_v1.protective_state import ProtectiveState
from jarvis_v1.knowledge_reuse.reviewed_reuse import read_reviewed

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        user=pa.configured_owner_user()
        self.owner=session(user,kinds=("research_extraction","coding_accelerator"))
        self.svc,self.src=make_world(self.root,user=user)
        self.pkg=self.svc.build_research_review_package(self.src,principal=self.owner)
        bob=session("fixture-reviewer",kinds=("research_review",))
        self.receipt=rr.review_as_principal(self.pkg,bob,verdict="APPROVE",reasons=["synthetic fixture"],criteria_results={k:True for k in rr.ACCEPTANCE_CRITERIA})
        self.svc.apply_research_review(self.src,self.receipt,reviewer=bob)
        self.raw=canonical(self.svc.queue.get(self.src)["action_params"]["extraction"]).decode()
        self.dest="TASK_REUSE_DEST"
        self.svc.orchestrator.submit(manifest(self.dest,created_by=self.owner.subject,tenant_id=self.owner.tenant_id),action="check_file_hash",action_params={})
        rec=self.svc.queue.claim_next("fixture")
        self.assertEqual(rec["task_id"],self.dest)
        self.store=sd.DelegationStore(self.root/"grants.json")
        self.g=sd.issue(self.store,self.owner,service_id="cache-destination",kinds=["reviewed-fixture:"+digest([self.src,self.receipt["receipt_digest"],"p",self.raw])],ttl_s=30,queue=self.svc.queue,task_id=self.dest,claim_token=rec["dispatch_claim"]["token"])
        self.state=ProtectiveState(self.root/"stop.json");self.state.change(self.owner,"STOP",0);self.state.change(self.owner,"RUN",1)
        self.cache=AuthenticatedCandidateCache(self.root/"cache",principal=self.owner,model_digest="a"*64,verifier_digest="b"*64,context_digest="c"*64)
        g=patch("jarvis_v1.cache_pilot.authenticated_candidate_cache.model_load_allowed",return_value=(True,"LEASE_FREE"));g.start();self.addCleanup(g.stop)
        self.assertTrue(self.cache.put("p",self.raw))
    def read(self):return read_reviewed(self.svc,self.cache,self.store,self.g.secret,self.state,self.src,"p")
    def test_accepted_source(self):
        self.assertEqual(self.svc.queue.get(self.src)["state"],"PROPOSAL_ACCEPTED")
        self.assertFalse(self.svc.queue.get(self.src).get("dispatch_claim"))
        self.assertEqual(self.read(),self.raw)
    def test_revoked(self):
        sd.revoke(self.store,self.owner,self.g.delegation_id);self.assertIsNone(self.read())
    def test_stop(self):
        self.state.change(self.owner,"STOP",2);self.assertIsNone(self.read())
    def test_wrong_content(self):
        self.cache.put("p","{}");self.assertIsNone(self.read())
    def test_missing_event(self):
        with patch.object(self.svc.ledger,"read_for_task",return_value=[]):self.assertIsNone(self.read())
    def test_tampered_receipt(self):
        original=self.svc.queue.get
        def get(t):
            r=original(t)
            if t==self.src:r["review_receipt"]["reasons"]=["changed"]
            return r
        with patch.object(self.svc.queue,"get",side_effect=get):self.assertIsNone(self.read())
