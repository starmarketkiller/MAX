import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest,tempfile,time
from pathlib import Path
from openjarvis.tools._stubs import BaseTool,ToolSpec
from openjarvis.core.types import ToolCall,ToolResult
from jarvis_v1 import principal_admission as pa,service_delegation as sd
from jarvis_v1.operational_cycle import _manifest
from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.openjarvis_pilot.nexus_executor import fixture_executor
class Fixture(BaseTool):
    tool_id="nexus_fixture"
    def __init__(self):self.calls=0
    @property
    def spec(self):return ToolSpec(name=self.tool_id,description="synthetic",parameters={"type":"object","properties":{}},required_capabilities=["tool:invoke"])
    def execute(self,**params):
        self.calls+=1
        return ToolResult(tool_name=self.tool_id,content="fixture")
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=Path(self.tmp.name)
        self.o=Orchestrator(queue_path=str(p/"q.json"),ledger_path=str(p/"l.jsonl"))
        self.owner=pa.admit_from_session("synthetic",lambda _:{"sub":pa.configured_owner_user(),"jti":"oja","exp":time.time()+300},kinds=["collaboration"])
        m=_manifest(dict(task_id="TASK_OJA_FIXTURE",title="Fixture",objective="Test tool admission",fixture="report.xml",mission_id="OJA-02"))
        m.update(created_by=self.owner.subject,tenant_id=self.owner.tenant_id)
        self.tid,_=self.o.submit_idempotent(m,idempotency_scope="oja",idempotency_key="one")
        rec=self.o.queue.claim_next("oja");self.token=rec["dispatch_claim"]["token"]
        self.store=sd.DelegationStore(p/"grants.json")
        self.g=sd.issue(self.store,self.owner,service_id="safety-writer",kinds=["collaboration"],ttl_s=60,queue=self.o.queue,task_id=self.tid,claim_token=self.token)
        self.principal=sd.admit_from_delegation(self.store,self.g.secret,queue=self.o.queue,kinds=["collaboration"])
        self.tool=Fixture();self.stop=False
        self.ex=fixture_executor(self.tool,self.principal,lambda:self.stop)
    def call(self,name="nexus_fixture"):return self.ex.execute(ToolCall(id="1",name=name,arguments="{}"))
    def test_allowed(self):
        self.assertTrue(self.call().success);self.assertEqual(self.tool.calls,1)
    def test_revoked_after_creation(self):
        sd.revoke(self.store,self.owner,self.g.delegation_id)
        self.assertFalse(self.call().success);self.assertEqual(self.tool.calls,0)
    def test_released_after_creation(self):
        self.o.queue.release_claim(self.tid,self.token)
        self.assertFalse(self.call().success);self.assertEqual(self.tool.calls,0)
    def test_stop(self):
        self.stop=True
        self.assertFalse(self.call().success);self.assertEqual(self.tool.calls,0)
    def test_unknown(self):
        self.assertFalse(self.call("unknown").success);self.assertEqual(self.tool.calls,0)
    def test_policy_denial(self):
        self.ex._capability_policy.deny(self.principal.subject,"tool:invoke")
        self.assertFalse(self.call().success);self.assertEqual(self.tool.calls,0)
    def test_wrong_service(self):
        g=sd.issue(self.store,self.owner,service_id="other",kinds=["collaboration"],ttl_s=60,queue=self.o.queue,task_id=self.tid,claim_token=self.token)
        p=sd.admit_from_delegation(self.store,g.secret,queue=self.o.queue,kinds=["collaboration"])
        with self.assertRaises(PermissionError):fixture_executor(self.tool,p,lambda:False)
