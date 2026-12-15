import pytest
from test_safety_pilot_effect_gate_02 import world
from jarvis_v1.safety_pilot.owner_fixture import issue_fixture,OwnerFixtureGate
from jarvis_v1 import principal_admission as pa, service_delegation as sd

@pytest.mark.parametrize("mode",["valid","changed","ordinary_grant","revoked","released","replay","service_issuer"])
def test_owner_bound_fixture(world,mode):
    o,owner,store,g,tid,token,root=world
    if mode=="service_issuer":
        service=sd.admit_from_delegation(store,g.secret,queue=o.queue,kinds=["collaboration"])
        with pytest.raises(pa.AdmissionDenied):issue_fixture(store,service,o.queue,tid,token,b"approved")
        return
    if mode!="ordinary_grant":g=issue_fixture(store,owner,o.queue,tid,token,b"approved")
    gate=OwnerFixtureGate(store,o.queue,root,task_id=tid,tenant=owner.tenant_id,delegation_id=g.delegation_id,stopped=lambda:False,payload=b"approved")
    if mode=="revoked":sd.revoke(store,owner,g.delegation_id)
    if mode=="released":o.queue.release_claim(tid,token)
    if mode in ("valid","replay"):
        assert gate.publish(g.secret,b"approved").read_bytes()==b"approved"
        if mode=="replay":
            with pytest.raises(PermissionError):gate.publish(g.secret,b"approved")
    else:
        with pytest.raises((PermissionError,pa.AdmissionDenied)):gate.publish(g.secret,b"changed" if mode=="changed" else b"approved")
        assert not (root/"result.txt").exists()
