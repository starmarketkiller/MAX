import time
import multiprocessing as mp
import pytest
from test_safety_pilot_effect_gate_02 import world
from jarvis_v1.safety_pilot.owner_fixture import issue_fixture
from jarvis_v1.safety_pilot.consumption_gate import ConsumptionGate
from jarvis_v1 import service_delegation as sd,principal_admission as pa
from orchestrator_v1.core.orchestrator import Orchestrator

def _worker(q,l,gr,root,tid,tenant,gid,secret,ready,start,out):
    o=Orchestrator(queue_path=q,ledger_path=l)
    gate=ConsumptionGate(sd.DelegationStore(gr),o.queue,root,task_id=tid,tenant=tenant,delegation_id=gid,stopped=lambda:False,payload=b"approved")
    ready.put(True)
    if not start.wait(10):out.put("TIMEOUT");return
    try:gate.publish(secret,b"approved");out.put("PASS")
    except PermissionError:out.put("DENIED")
    except Exception as e:out.put(type(e).__name__)

def setup(world):
    o,owner,store,g,tid,tok,root=world
    g=issue_fixture(store,owner,o.queue,tid,tok,b"approved")
    gate=ConsumptionGate(store,o.queue,root,task_id=tid,tenant=owner.tenant_id,delegation_id=g.delegation_id,stopped=lambda:False,payload=b"approved")
    return o,owner,store,g,tid,tok,root,gate

def test_concurrent(world):
    o,owner,store,g,tid,tok,root,gate=setup(world)
    ctx=mp.get_context("spawn");ready=ctx.Queue();out=ctx.Queue();start=ctx.Event()
    args=(str(o.queue.path),str(root.parent/"l.jsonl"),str(store.path),str(root),tid,owner.tenant_id,g.delegation_id,g.secret,ready,start,out)
    ps=[ctx.Process(target=_worker,args=args) for _ in range(2)]
    try:
        for p in ps:p.start()
        for p in ps:assert ready.get(timeout=10)
        start.set()
        assert sorted(out.get(timeout=10) for _ in ps)==["DENIED","PASS"]
        assert (root/"result.txt").read_bytes()==b"approved"
    finally:
        for p in ps:
            p.join(3)
            if p.is_alive():p.terminate();p.join()
def test_deleted_result_no_replay(world):
    *_,g,tid,tok,root,gate=setup(world)
    gate.publish(g.secret,b"approved").unlink()
    with pytest.raises(PermissionError):gate.publish(g.secret,b"approved")
def test_revoked_first(world):
    o,owner,store,g,tid,tok,root,gate=setup(world)
    sd.revoke(store,owner,g.delegation_id)
    with pytest.raises(pa.AdmissionDenied):gate.publish(g.secret,b"approved")
    assert not list(root.iterdir())
def test_expiry(world):
    o,owner,store,_,tid,tok,root,_=setup(world)
    import hashlib
    g=sd.issue(store,owner,service_id="safety-writer",kinds=["collaboration","fixture:"+hashlib.sha256(b"approved").hexdigest()],ttl_s=.2,queue=o.queue,task_id=tid,claim_token=tok)
    gate=ConsumptionGate(store,o.queue,root,task_id=tid,tenant=owner.tenant_id,delegation_id=g.delegation_id,stopped=lambda:False,payload=b"approved")
    time.sleep(.25)
    with pytest.raises(pa.AdmissionDenied):gate.publish(g.secret,b"approved")
    assert not list(root.iterdir())
def test_burn_on_failure(world):
    *_,g,tid,tok,root,gate=setup(world)
    (root/"stage.tmp").write_bytes(b"existing")
    with pytest.raises(FileExistsError):gate.publish(g.secret,b"approved")
    (root/"stage.tmp").unlink()
    with pytest.raises(PermissionError):gate.publish(g.secret,b"approved")
    assert not (root/"result.txt").exists()
