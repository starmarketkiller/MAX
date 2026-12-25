"""Isolated exercise of the real app.py review routes. Fixture JWT is not real VEGETA or OWNER authentication."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


def main():
    out = Path(os.environ.get("OAC_PR08_OUT") or (Path(tempfile.gettempdir()) / "oac_pr08_app"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    if state.exists():
        import shutil
        shutil.rmtree(state)
    state.mkdir()
    os.environ["NEXUS_MIN_STATE"] = str(state)
    os.environ["NEXUS_SERVICE_DELEGATIONS"] = str(state / "delegations.json")
    os.environ["NEXUS_ENV"] = "DEVELOPMENT"
    os.environ["NEXUS_AUTO_MIGRATE"] = "true"
    os.environ["NEXUS_SEED_ON_START"] = "false"
    os.environ["NEXUS_DUKASCOPY_AUTOFETCH"] = "false"
    os.environ["NEXUS_QUEUE_DISPATCHER_ENABLED"] = "false"
    os.environ["NEXUS_JWT_SECRET"] = "pr08-isolated-fixture-secret"
    os.environ["NEXUS_DB_PATH"] = str(state / "nexus.db")
    os.environ["OAC_REAL_INFERENCE"] = "0"
    from fastapi.testclient import TestClient
    import app as backend
    from jarvis_v1.minimum import loop, review_bridge
    from jarvis_v1 import principal_admission as pa
    from jarvis_v1 import service_delegation as sd
    from oac_pr07_fixture import owner_session, task_bound_vegeta

    owner = owner_session(pa, "pr08-app-owner")
    review_bridge.admit_owner_readonly(owner)
    loop.submit_readonly_oac011()
    claimed = loop.run_mission()
    task = loop.queue().get("TASK_OAC_011")
    token = task["dispatch_claim"]["token"]
    attempt = int(task["dispatch_attempts"])
    snapshot = review_bridge.server_snapshot("OAC-011", attempt, require_live_claim=True)
    store = sd.DelegationStore(state / "delegations.json")
    issued, principal = task_bound_vegeta(sd, store, owner, loop, "TASK_OAC_011", token)
    owner_jwt, _ = backend.make_jwt(pa.configured_owner_user())
    packet = dict(snapshot, verdict="APPROVE")
    with TestClient(backend.app) as client:
        unauth = client.get("/api/jarvis/minimum/independent-review/f2", params={"mission_id": "OAC-011", "attempt": attempt})
        before = client.get("/api/jarvis/minimum/independent-review/f2", params={"mission_id": "OAC-011", "attempt": attempt},
                            headers={"X-Nexus-Delegation": issued.secret})
        submitted = client.post("/api/jarvis/minimum/independent-review", json=packet,
                                headers={"X-Nexus-Delegation": issued.secret})
        consumed = client.post("/api/jarvis/minimum/independent-review/consume",
                               json={"mission_id": "OAC-011", "attempt": attempt},
                               headers={"X-Nexus-Delegation": issued.secret})
        f2 = client.get("/api/jarvis/minimum/independent-review/f2", params={"mission_id": "OAC-011", "attempt": attempt},
                        headers={"Authorization": "Bearer " + owner_jwt})
        stranger = client.get("/api/jarvis/minimum/independent-review/f2", params={"mission_id": "OAC-011", "attempt": attempt},
                              headers={"Authorization": "Bearer not-a-session"})
    result = {
        "kind": "REAL_APP_ROUTE_ISOLATED_FIXTURE_PRINCIPAL",
        "real_vegeta_authentication": False,
        "owner_admission_executed": False,
        "fixture_owner_admission": True,
        "coordinator": claimed.get("outcome"),
        "unauth_f2": unauth.status_code,
        "f2_before": before.status_code,
        "submit": submitted.status_code,
        "consume": consumed.status_code,
        "consume_body": consumed.json() if consumed.headers.get("content-type", "").startswith("application/json") else None,
        "f2_owner": f2.status_code,
        "f2_owner_body": {k: (f2.json() or {}).get(k) for k in ("accepted", "review_consumed", "execution_authorized", "gate")} if f2.status_code == 200 else f2.json(),
        "stranger_f2": stranger.status_code,
        "queue_state": loop.queue().get("TASK_OAC_011").get("state"),
        "admission_status": review_bridge.prepared_oac011()["admission_status"],
    }
    path = out / "app_route.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    ok = (claimed.get("outcome") == "AWAITING_AUTHENTICATED_REVIEW" and unauth.status_code in (401, 403)
          and submitted.status_code == 200 and consumed.status_code == 200
          and (consumed.json().get("completion") or {}).get("outcome") == "COMPLETED_READ_ONLY"
          and f2.status_code == 200 and f2.json().get("review_consumed") is True
          and f2.json().get("execution_authorized") is False and stranger.status_code in (401, 403)
          and result["queue_state"] == "COMPLETED" and result["admission_status"] == "PREPARED_NOT_ADMITTED")
    print(json.dumps(result, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
