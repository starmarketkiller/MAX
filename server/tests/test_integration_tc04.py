"""TC-04 - pickup claim at the local-agent bridge: identity, uniqueness across processes, renew authority, revocation, idempotent claim events,
STOP-required fail-closed start and the canonical configuration witness. Real queue, real bridge, no model, no network."""
from __future__ import annotations

import ast
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from orchestrator_v1.core.identity_lock import IdentityLock  # noqa: E402
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from test_bridge_authority_tc02 import CAP, build, job, state, waiting  # noqa: E402


def events(orch, event_type, task_id=None):
    return [e for e in orch.ledger.read_all() if e["event_type"] == event_type and (task_id is None or e["task_id"] == task_id)]


def owner_bridge(tmp_path, stop_state=None):
    """Bridge whose admit = owner_admit + the STOP state, exactly as app.py wires it."""
    holder = {}
    orch, bridge = build(tmp_path, admit=lambda task_id: holder["admit"](task_id))
    holder["admit"] = da.build_dispatch_admit(orch.queue, base=da.owner_admit(orch.queue), state_path=stop_state)
    return orch, bridge


# ---- the pickup claim ---------------------------------------------------------------------------------------------------------------
def test_the_pickup_claim_records_identity_attempt_and_task(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_C1")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert lease["attempt"] == 1 and len(lease["claim_id"]) == 16 and lease["claim_id"] != lease["token"]
    assert lease["identity"] == {"bridge_id": "pc-1", "authenticated": False, "scheme": "SHARED_SECRET_DECLARED_ID"}
    assert lease["task_digest"] == bridge._task_digest(job(bridge, "TASK_C1"))


def test_the_claim_id_is_not_the_token_and_the_token_is_never_in_the_ledger(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_C2")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert lease["token"] not in Path(orch.ledger.path).read_text(encoding="utf-8")


def test_authenticated_identity_required_fails_closed_with_the_shared_secret(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.require_authenticated_identity = True
    waiting(orch, "TASK_C3")
    assert bridge.claim("pc-1", [CAP]) is None
    j = job(bridge, "TASK_C3")
    assert j["status"] == "QUEUED" and j["attempts"] == 0 and j["lease"] is None


def test_authenticated_identity_required_allows_the_protocol_v2_path(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.admission = lambda **kw: True                      # the verified protocol-v2 admission is configured
    bridge.require_authenticated_identity = True
    waiting(orch, "TASK_C4")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert lease["identity"]["authenticated"] is True and lease["identity"]["scheme"] == "NEXUS-BRIDGE-2"


def test_the_default_does_not_require_an_authenticated_identity(tmp_path):
    orch, bridge = build(tmp_path)
    assert bridge.require_authenticated_identity is False
    waiting(orch, "TASK_C5")
    assert bridge.claim("pc-1", [CAP]) is not None


def test_a_task_changed_after_the_pickup_is_not_accepted(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_C6")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    data = json.loads(Path(bridge.state_path).read_text(encoding="utf-8"))
    data["jobs"]["TASK_C6"]["task_record"]["action_params"] = {"tampered": True}
    Path(bridge.state_path).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PermissionError, match="no longer matches"):
        bridge.submit_result("TASK_C6", "pc-1", lease["token"], "r1", "x", {})


# ---- uniqueness and atomicity ---------------------------------------------------------------------------------------------------------
def test_the_state_file_is_guarded_by_a_cross_process_lock_while_claiming(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_A1")
    lock_path = bridge.state_path.with_suffix(bridge.state_path.suffix + ".lock")
    seen = []
    real_load = bridge._load

    def probing_load():
        def probe():
            try:
                with IdentityLock(lock_path, timeout=0.3, label="probe"):
                    seen.append("ACQUIRED")
            except TimeoutError:
                seen.append("BLOCKED")
        t = threading.Thread(target=probe)
        t.start()
        t.join()
        return real_load()
    bridge.status = lambda bridge_id=None: {"status": "ONLINE"}            # status() reads the file outside the critical section: keep the probe on the claim itself
    bridge._load = probing_load
    assert bridge.claim("pc-1", [CAP]) is not None
    assert seen and set(seen) == {"BLOCKED"}


def test_two_bridge_objects_on_one_state_file_hand_the_job_out_once(tmp_path):
    orch, first = build(tmp_path)
    second = LocalAgentBridgeV1(orch, state_path=first.state_path, secret="s" * 48)
    second.heartbeat("pc-2", [CAP])
    waiting(orch, "TASK_A2")
    got = []

    def go(bridge, name):
        got.append((name, bridge.claim(name, [CAP])))
    threads = [threading.Thread(target=go, args=(b, n)) for b, n in ((first, "pc-1"), (second, "pc-2")) * 3]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for _, c in got if c is not None) == 1
    assert job(first, "TASK_A2")["attempts"] == 1 and len(events(orch, "TASK_CLAIMED", "TASK_A2")) == 1


def test_an_expired_claim_is_taken_over_once_and_the_old_token_is_dead(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.heartbeat("pc-2", [CAP])
    waiting(orch, "TASK_A3")
    old = bridge.claim("pc-1", [CAP])["lease"]
    data = json.loads(Path(bridge.state_path).read_text(encoding="utf-8"))
    data["jobs"]["TASK_A3"]["lease"]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    Path(bridge.state_path).write_text(json.dumps(data), encoding="utf-8")
    new = bridge.claim("pc-2", [CAP])["lease"]
    assert new["claim_id"] != old["claim_id"] and new["attempt"] == 2
    with pytest.raises(PermissionError):
        bridge.submit_result("TASK_A3", "pc-1", old["token"], "r1", "x", {})
    assert bridge.claim("pc-1", [CAP]) is None


# ---- idempotent claim events and recovery after an interruption -----------------------------------------------------------------------
def test_a_pickup_leaves_exactly_one_claim_event_and_no_start_event(tmp_path):
    """History: TC04 asserted a PAIR (claim + start) at pickup. TC-06 (M2) removed the start from the pickup: a pickup is not an execution;
    TASK_EXECUTION_STARTED is written only when the authenticated worker reports it (test_result_commit_tc06)."""
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_E1")
    claim_id = bridge.claim("pc-1", [CAP])["lease"]["claim_id"]
    assert [e["payload"]["claim_id"] for e in events(orch, "TASK_CLAIMED", "TASK_E1")] == [claim_id]
    assert events(orch, "TASK_EXECUTION_STARTED", "TASK_E1") == []
    assert bridge.reconcile_claim_events() == 0                                  # nothing to add: idempotent


def test_an_interruption_between_the_state_write_and_the_events_is_reconciled_once(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_E2")
    bridge._claim_events = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash"))      # the process dies after the state was saved
    with pytest.raises(RuntimeError):
        bridge.claim("pc-1", [CAP])
    assert job(bridge, "TASK_E2")["status"] == "LEASED" and events(orch, "TASK_CLAIMED", "TASK_E2") == []
    restarted = LocalAgentBridgeV1(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_claim_events() == 1                                 # TC-06: one claim event (no start event at pickup)
    assert restarted.reconcile_claim_events() == 0 and len(events(orch, "TASK_CLAIMED", "TASK_E2")) == 1


def test_reconciling_never_touches_a_job_that_is_not_leased(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_E3")
    assert bridge.reconcile_claim_events() == 0 and events(orch, "TASK_CLAIMED") == []


# ---- authority at renew -----------------------------------------------------------------------------------------------------------------
def test_renew_extends_the_lease_while_the_authority_holds(tmp_path):
    orch, bridge = owner_bridge(tmp_path, stop_state=state(tmp_path, "RUN"))
    waiting(orch, "TASK_R1")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert bridge.renew("TASK_R1", "pc-1", lease["token"])["lease_expires_at"] >= lease["expires_at"]


def test_renew_is_refused_after_a_stop_and_the_lease_is_not_extended(tmp_path):
    run = state(tmp_path, "RUN")
    orch, bridge = owner_bridge(tmp_path, stop_state=run)
    waiting(orch, "TASK_R2")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    run.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    with pytest.raises(PermissionError, match="authority withdrawn"):
        bridge.renew("TASK_R2", "pc-1", lease["token"])
    assert job(bridge, "TASK_R2")["lease"]["expires_at"] == lease["expires_at"]


# ---- revocation -------------------------------------------------------------------------------------------------------------------------
def test_revoking_a_pickup_kills_the_token_and_the_job_is_never_handed_out_again(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_V1")
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert bridge.revoke_pickup("TASK_V1", "OWNER_REVOKED") is True
    with pytest.raises(PermissionError):
        bridge.submit_result("TASK_V1", "pc-1", lease["token"], "r1", "x", {})
    with pytest.raises(PermissionError):
        bridge.renew("TASK_V1", "pc-1", lease["token"])
    assert bridge.claim("pc-1", [CAP]) is None and job(bridge, "TASK_V1")["status"] == "REVOKED"
    assert job(bridge, "TASK_V1")["lease"] is None            # the revoked token is not kept in the state file


def test_revocation_is_idempotent_and_leaves_one_event(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_V2")
    bridge.claim("pc-1", [CAP])
    assert bridge.revoke_pickup("TASK_V2") is True and bridge.revoke_pickup("TASK_V2") is False
    assert [e["payload"]["failure_class"] for e in events(orch, "TASK_BLOCKED", "TASK_V2")] == ["PICKUP_REVOKED"]


def test_revoking_an_unknown_job_is_a_no_op(tmp_path):
    orch, bridge = build(tmp_path)
    assert bridge.revoke_pickup("TASK_NOPE") is False


def test_a_queued_job_can_be_revoked_before_any_pickup(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_V3")
    assert bridge.revoke_pickup("TASK_V3") is True and bridge.claim("pc-1", [CAP]) is None


# ---- STOP required: fail-closed start without inventing RUN ---------------------------------------------------------------------------
def test_a_required_but_missing_state_denies_everything(monkeypatch, tmp_path):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.setenv(da.REQUIRED_ENV, "1")
    assert da.build_dispatch_admit(None)("ANY") is False


def test_a_required_state_does_not_create_the_state_file(monkeypatch, tmp_path):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.setenv(da.REQUIRED_ENV, "true")
    da.build_dispatch_admit(None)
    assert list(tmp_path.iterdir()) == []


def test_off_does_not_defeat_a_required_state(monkeypatch):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.setenv(da.REQUIRED_ENV, "yes")
    assert da.build_dispatch_admit(None, mode="off")("ANY") is False


def test_a_required_state_that_is_present_is_governed_by_it(monkeypatch, tmp_path):
    monkeypatch.setenv(da.REQUIRED_ENV, "1")
    assert da.build_dispatch_admit(None, mode="off", state_path=state(tmp_path, "RUN"))("ANY") is True
    assert da.build_dispatch_admit(None, mode="off", state_path=state(tmp_path, "STOP"))("ANY") is False


@pytest.mark.parametrize("raw", [None, "", "0", "false", "no", "off", "maybe"])
def test_the_requirement_is_opt_in(raw):
    assert da.state_required(raw if raw is not None else "") is False


def test_without_the_requirement_a_missing_state_keeps_the_previous_behaviour(monkeypatch):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.delenv(da.REQUIRED_ENV, raising=False)
    assert da.build_dispatch_admit(None, mode="off") is None


# ---- the configuration is witnessed in the canonical ledger -----------------------------------------------------------------------------
@pytest.fixture
def ledger(tmp_path):
    from orchestrator_v1.core.ledger import EventLedger
    return EventLedger(tmp_path / "ledger.jsonl")


def test_the_witness_records_a_rollback(monkeypatch, ledger):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.delenv(da.REQUIRED_ENV, raising=False)
    event = da.config_witness(ledger, mode="off")
    assert event["payload"]["tool"] == "dispatch_admission_config"
    assert event["payload"]["authority_check"] == "OFF" and event["payload"]["protective_state"] == "NONE"


def test_the_witness_records_enforced_and_a_missing_required_state(monkeypatch, ledger):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.setenv(da.REQUIRED_ENV, "1")
    payload = da.config_witness(ledger, mode="on")["payload"]
    assert payload["authority_check"] == "ENFORCED" and payload["protective_state"] == "REQUIRED_MISSING"


def test_the_witness_never_writes_the_state_path(monkeypatch, ledger, tmp_path):
    secret_looking = tmp_path / "very_private_state_name.json"
    event = da.config_witness(ledger, mode="on", state_path=secret_looking)
    assert event["payload"]["protective_state"] == "CONFIGURED"
    assert "very_private_state_name" not in Path(ledger.path).read_text(encoding="utf-8")


def test_every_witness_call_adds_an_event(monkeypatch, ledger):
    da.config_witness(ledger, mode="off")
    da.config_witness(ledger, mode="off")
    assert len([e for e in ledger.read_all() if e["payload"].get("tool") == "dispatch_admission_config"]) == 2


# ---- app.py wiring (static) -------------------------------------------------------------------------------------------------------------
def app_source():
    return (SERVER / "app.py").read_text(encoding="utf-8")


def test_app_passes_the_identity_requirement_to_the_bridge():
    tree = ast.parse(app_source())
    [call] = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "LocalAgentBridgeV1"]
    assert "require_authenticated_identity" in {k.arg for k in call.keywords}


def test_app_witnesses_the_configuration_and_reconciles_claims_at_start():
    src = app_source()
    assert "config_witness(JARVIS_SERVICE.orchestrator.ledger" in src and "JARVIS_LOCAL_AGENT_BRIDGE.reconcile_claim_events()" in src
