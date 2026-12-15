import time
from unittest.mock import patch
import pytest
from jarvis_v1 import principal_admission as pa
from jarvis_v1.operational_cycle import _manifest
from orchestrator_v1.core.orchestrator import Orchestrator
from core.dispatcher import DurableQueueDispatcher
from jarvis_v1.safety_pilot.admission_gate import AdmissionGate

@pytest.mark.parametrize("mode",["valid","stopped","revoked","wrong_action","wrong_task","level_one","foreign_tenant"])
def test_dispatch_boundary(tmp_path,mode):
    o=Orchestrator(queue_path=str(tmp_path/"q.json"),ledger_path=str(tmp_path/"l.jsonl"))
    valid=[True]
    def decode(_):
        if not valid[0]:raise PermissionError("revoked")
        return {"sub":pa.configured_owner_user(),"jti":"safety-pilot","exp":time.time()+300}
    p=pa.admit_from_session("synthetic",decode,kinds=["collaboration"])
    m=_manifest(dict(task_id="TASK_SAFETY_PILOT",title="Safety test",objective="Isolated test",fixture="report.xml",mission_id="SAFETY-01"))
    m.update(created_by=p.subject,tenant_id=p.tenant_id if mode!="foreign_tenant" else "tenant-other")
    tid,_=o.submit_idempotent(m,idempotency_scope="safety-pilot",idempotency_key="one",action="safety_fixture",action_params={})
    gate=AdmissionGate(o.queue,p,allowed_task=tid if mode!="wrong_task" else "TASK_OTHER",allowed_action="safety_fixture" if mode!="wrong_action" else "other",level=1 if mode=="level_one" else 2,stopped=lambda:mode=="stopped")
    if mode=="revoked":valid[0]=False
    with patch.object(o,"process_task") as execute:
        assert DurableQueueDispatcher(o,lease_seconds=30,admit=gate).run_once()
        assert execute.call_count==(1 if mode=="valid" else 0)
    if mode!="valid":
        assert o.queue.get(tid)["state"]=="BLOCKED"
        assert any(e["event_type"]=="TASK_BLOCKED" for e in o.ledger.read_for_task(tid))
