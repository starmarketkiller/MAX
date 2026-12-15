"""Gate 02 / Mission C: gaps found by mutation (S05) on the ported SAFETY_PILOT_07 effect gate."""
import pytest

from jarvis_v1 import principal_admission as pa, service_delegation as sd
from jarvis_v1.safety_pilot.effect_gate import EffectGate
from test_safety_pilot_effect_gate_02 import world  # noqa: F401 - fixture


def test_a_grant_issued_to_another_service_is_refused_even_when_task_tenant_and_id_match(world):
    o, owner, store, g, tid, token, root = world
    other = sd.issue(store, owner, service_id="other-writer", kinds=["collaboration"], ttl_s=60, queue=o.queue, task_id=tid, claim_token=token)
    gate = EffectGate(store, o.queue, root, task_id=tid, tenant=owner.tenant_id, delegation_id=other.delegation_id, stopped=lambda: False)
    with pytest.raises((PermissionError, pa.AdmissionDenied)):
        gate.publish(other.secret, b"fixture")
    assert not (root / "result.txt").exists() and not (root / "stage.tmp").exists()


def test_the_intended_service_still_publishes(world):
    o, owner, store, g, tid, token, root = world
    gate = EffectGate(store, o.queue, root, task_id=tid, tenant=owner.tenant_id, delegation_id=g.delegation_id, stopped=lambda: False)
    assert gate.publish(g.secret, b"fixture").read_bytes() == b"fixture"
