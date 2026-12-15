import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests'), _os.path.dirname(_SERVER)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import unittest,copy
from unittest.mock import patch
import test_knowledge_reuse_bound_knowledge_03 as kb
import test_dependency_impact_02_gate_02 as seed
from jarvis_v1.knowledge_reuse.graph_binding import read_graph_bound,graph_pin
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest
from jarvis_v1 import service_delegation as sd

class Tests(unittest.TestCase):
    def setUp(self):
        self.k=kb.Tests();self.addCleanup(self.k.doCleanups);self.k.setUp()
        self.w=seed.Tests();self.addCleanup(self.w.doCleanups);self.w.setUp()
        self.pin=graph_pin(self.w.s);self.work=seed.C
        self.g=self.issue()
    def issue(self):
        k=self.k;b=k.b
        kinds=["reviewed-fixture:"+digest([b.src,b.receipt["receipt_digest"],"p",b.raw]),"knowledge-fixture:"+digest([b.src,"p",k.required]),"graph-fixture:"+digest([b.src,"p",self.work,self.pin,k.required])]
        return sd.issue(b.store,b.owner,service_id="cache-destination",kinds=kinds,ttl_s=30,queue=b.svc.queue,task_id=b.dest,claim_token=b.svc.queue.get(b.dest)["dispatch_claim"]["token"])
    def read(self):
        k=self.k;b=k.b
        return read_graph_bound(b.svc,b.cache,b.store,self.g.secret,b.state,b.src,"p",graph=self.w.s,work_id=self.work,pin=self.pin,required=k.required,load_claims=lambda:copy.deepcopy(k.claims))
    def change(self):
        self.w.s.apply_work_graph_transaction(lambda g:g["workstreams"][0].update(title="changed"))
    def test_allowed(self):self.assertEqual(self.read(),self.k.b.raw)
    def test_graph_change(self):
        self.change();self.assertIsNone(self.read())
    def test_repin_denied(self):
        self.change();self.pin=graph_pin(self.w.s);self.assertIsNone(self.read())
    def test_mapping_change(self):
        self.work=seed.B;self.assertIsNone(self.read())
    def test_missing_graph_grant(self):
        self.g=self.k.g;self.assertIsNone(self.read())
    def test_graph_change_during_read(self):
        original=self.k.b.cache.get
        def get(p):
            raw=original(p);self.change();return raw
        with patch.object(self.k.b.cache,"get",side_effect=get):self.assertIsNone(self.read())
    def test_invalid_claim(self):
        self.k.c["evidence_status"]="invalidated";self.assertIsNone(self.read())
    def test_inconsistent_graph_even_if_repinned(self):
        self.w.s.apply_work_graph_transaction(lambda g:g["dependencies"].pop())
        self.pin=graph_pin(self.w.s);self.g=self.issue();self.assertIsNone(self.read())
