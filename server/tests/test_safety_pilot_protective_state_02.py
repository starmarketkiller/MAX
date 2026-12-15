import pytest
from unittest.mock import patch
from test_safety_pilot_effect_gate_02 import world
from test_safety_pilot_consumption_gate_02 import setup
from jarvis_v1.protective_state import ProtectiveState
from jarvis_v1 import principal_admission as pa, service_delegation as sd
from core.dispatcher import DurableQueueDispatcher
from jarvis_v1.safety_pilot.consumption_gate import ConsumptionGate

def test_missing_corrupt_fail_closed(world):
    *_,root=world
    s=ProtectiveState(root/"stop.json")
    assert s.stopped()
    s.path.write_text("invalid")
    assert s.stopped()

def test_owner_transitions_persist(world):
    o,owner,store,g,tid,tok,root=world
    s=ProtectiveState(root/"stop.json")
    with pytest.raises(PermissionError):s.change(owner,"RUN",0)
    assert s.change(owner,"STOP",0)["generation"]==1
    s.change(owner,"RUN",1)
    assert not ProtectiveState(s.path).stopped()
    s.change(owner,"STOP",2)
    assert ProtectiveState(s.path).stopped()
    with pytest.raises(PermissionError):s.change(owner,"RUN",2)

def test_service_cannot_resume(world):
    o,owner,store,g,tid,tok,root=world
    s=ProtectiveState(root/"stop.json")
    s.change(owner,"STOP",0)
    p=sd.admit_from_delegation(store,g.secret,queue=o.queue,kinds=["collaboration"])
    with pytest.raises(pa.AdmissionDenied):s.change(p,"RUN",1)
    assert s.stopped()

def test_dispatcher_yields(world):
    o,owner,store,g,tid,tok,root=world
    s=ProtectiveState(root/"stop.json")
    with patch.object(o.queue,"claim_next") as claim:
        assert not DurableQueueDispatcher(o,yield_predicate=s.stopped).run_once()
        claim.assert_not_called()

def test_effect_denied(world):
    o,owner,store,g,tid,tok,root,_=setup(world)
    s=ProtectiveState(root/"stop.json")
    s.change(owner,"STOP",0)
    gate=ConsumptionGate(store,o.queue,root,task_id=tid,tenant=owner.tenant_id,delegation_id=g.delegation_id,stopped=s.stopped,payload=b"approved")
    with pytest.raises(PermissionError):gate.publish(g.secret,b"approved")
    assert not (root/"result.txt").exists()
