import time
import pytest
from jarvis_v1 import principal_admission as pa, service_delegation as sd
from jarvis_v1.operational_cycle import _manifest
from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.safety_pilot.effect_gate import EffectGate

@pytest.fixture
def world(tmp_path):
    o=Orchestrator(queue_path=str(tmp_path/"q.json"),ledger_path=str(tmp_path/"l.jsonl"))
    owner=pa.admit_from_session("synthetic",lambda _:{"sub":pa.configured_owner_user(),"jti":"safety-effect","exp":time.time()+300},kinds=["collaboration"])
    m=_manifest(dict(task_id="TASK_SAFETY_EFFECT",title="Safety test",objective="Isolated effect",fixture="report.xml",mission_id="SAFETY-03"))
    m.update(created_by=owner.subject,tenant_id=owner.tenant_id)
    tid,_=o.submit_idempotent(m,idempotency_scope="effect",idempotency_key="one")
    rec=o.queue.claim_next("effect")
    token=rec["dispatch_claim"]["token"]
    store=sd.DelegationStore(tmp_path/"grants.json")
    g=sd.issue(store,owner,service_id="safety-writer",kinds=["collaboration"],ttl_s=60,queue=o.queue,task_id=tid,claim_token=token)
    root=tmp_path/"effects";root.mkdir()
    return o,owner,store,g,tid,token,root

@pytest.mark.parametrize("mode",["valid","revoke_between","release_between","stop_between","wrong_grant","wrong_tenant","invalid_payload"])
def test_effect(world,mode):
    o,owner,store,g,tid,token,root=world
    calls=[]
    def stopped():
        calls.append(1)
        if len(calls)==1:
            if mode=="revoke_between":sd.revoke(store,owner,g.delegation_id)
            if mode=="release_between":o.queue.release_claim(tid,token)
        return mode=="stop_between" and len(calls)>1
    gate=EffectGate(store,o.queue,root,task_id=tid,tenant=owner.tenant_id if mode!="wrong_tenant" else "other",delegation_id=g.delegation_id,stopped=stopped)
    secret=g.secret
    if mode=="wrong_grant":
        secret=sd.issue(store,owner,service_id="safety-writer",kinds=["collaboration"],ttl_s=60,queue=o.queue,task_id=tid,claim_token=token).secret
    if mode=="valid":
        assert gate.publish(secret,b"fixture").read_bytes()==b"fixture"
    else:
        with pytest.raises((PermissionError,pa.AdmissionDenied,ValueError)):
            gate.publish(secret,b"" if mode=="invalid_payload" else b"fixture")
        assert not (root/"result.txt").exists()
    assert not (root/"stage.tmp").exists()
