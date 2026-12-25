"""OAC-011 isolated productive read-only cycle. Fixture identity is not real VEGETA authentication."""
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


def main():
    out = Path(os.environ.get("OAC_PR07_OUT") or (Path(tempfile.gettempdir()) / "oac_pr07_readonly"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    if state.exists():
        import shutil
        shutil.rmtree(state)
    state.mkdir()
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.monotonic()
    from jarvis_v1.minimum import loop, review_bridge, common
    from jarvis_v1 import principal_admission as pa
    from jarvis_v1 import service_delegation as sd
    from oac_pr07_fixture import owner_session, task_bound_vegeta
    from oac_pr07_isolated_server import serve

    owner = owner_session(pa, "pr07-cycle-owner")
    review_bridge.admit_owner_readonly(owner)
    queued = loop.submit_readonly_oac011()
    claimed = loop.run_mission()
    task = loop.queue().get(loop.task_id_for("OAC-011"))
    token = (task.get("dispatch_claim") or {}).get("token")
    attempt = int(task.get("dispatch_attempts") or 0)
    snapshot = review_bridge.server_snapshot("OAC-011", attempt, require_live_claim=True)
    store = sd.DelegationStore(state / "delegations.json")
    issued, principal = task_bound_vegeta(sd, store, owner, loop, loop.task_id_for("OAC-011"), token)
    httpd = serve(store)
    port = httpd.server_address[1]
    packet = dict(snapshot, verdict="APPROVE")
    try:
        before = review_bridge.f2_readback("OAC-011", attempt)
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/jarvis/minimum/independent-review" % port,
            data=json.dumps(packet).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Nexus-Delegation": issued.secret}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            submitted = json.loads(resp.read().decode("utf-8"))
        recorded = review_bridge.f2_readback("OAC-011", attempt)
        creq = urllib.request.Request(
            "http://127.0.0.1:%d/api/jarvis/minimum/independent-review/consume" % port,
            data=json.dumps({"mission_id": "OAC-011", "attempt": attempt}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Nexus-Delegation": issued.secret}, method="POST")
        with urllib.request.urlopen(creq, timeout=10) as resp:
            consumed = json.loads(resp.read().decode("utf-8"))
        f2req = urllib.request.Request(
            "http://127.0.0.1:%d/api/jarvis/minimum/independent-review/f2?mission_id=OAC-011&attempt=%d" % (port, attempt),
            headers={"X-Nexus-Delegation": issued.secret})
        with urllib.request.urlopen(f2req, timeout=10) as resp:
            f2 = json.loads(resp.read().decode("utf-8"))
        completed = review_bridge.complete_readonly(principal, token)
    finally:
        httpd.shutdown()
        httpd.server_close()
    prepared = review_bridge.prepared_oac011()
    result = {
        "mission_id": "OAC-011", "attempt": attempt, "queued_state": queued.get("state"),
        "coordinator": claimed, "snapshot": snapshot, "f2_before_review": before,
        "submit": {k: submitted.get(k) for k in ("accepted", "state", "execution_authorized", "gate")},
        "f2_after_submit": {k: recorded.get(k) for k in ("accepted", "review_recorded", "review_consumed", "execution_authorized", "gate")},
        "consume": {k: consumed.get(k) for k in ("accepted", "state", "execution_authorized", "gate")},
        "f2_after_consume": {k: f2.get(k) for k in ("accepted", "review_recorded", "review_consumed", "execution_authorized", "gate", "attempt")},
        "completion": {k: completed.get(k) for k in ("accepted", "outcome", "attempt", "idempotent", "gate")},
        "queue_state": loop.queue().get(loop.task_id_for("OAC-011")).get("state"),
        "admission_status": prepared["admission_status"], "execution_authorized": False,
        "git_write": False, "knowledge_promotion": False, "generated_code_execution": False,
        "owner_admission_executed": False, "fixture_owner_admission": True, "real_vegeta_authentication": False, "premium_calls": 0,
        "kind": "ISOLATED_FIXTURE_CYCLE_NOT_REAL_VEGETA",
        "wall_s": round(time.monotonic() - t0, 3),
    }
    path = out / "readonly_cycle.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    ok = (claimed.get("outcome") == "AWAITING_AUTHENTICATED_REVIEW" and submitted.get("accepted")
          and not recorded.get("execution_authorized") and consumed.get("accepted") and f2.get("review_consumed")
          and not f2.get("execution_authorized") and completed.get("outcome") == "COMPLETED_READ_ONLY"
          and result["queue_state"] == "COMPLETED" and prepared["admission_status"] == "PREPARED_NOT_ADMITTED")
    print(json.dumps(result, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
