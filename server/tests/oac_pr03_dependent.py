"""Isolated two-task dependency and recovery proof. No native process kill, no inference, no market data."""
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


def main():
    out = Path(os.environ.get("OAC_PR03_OUT") or (Path(tempfile.gettempdir()) / "oac_pr03_dependent"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    if state.exists():
        import shutil
        shutil.rmtree(state)
    state.mkdir()
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.monotonic()
    run_id = "OAC-DEP-" + str(int(time.time()))

    from jarvis_v1.minimum import loop, receipts, common
    from orchestrator_v1.core.task_queue import TaskQueue

    q = TaskQueue(str(state / "task_queue.json"))
    man = loop.manifest_for({"mission_id": "OAC-011", "title": "dep", "goal": "two dependent tasks", "microtasks": [
        {"files_allowed": ["server/jarvis_v1/minimum/generated/register_delta.py"]}]})
    q.submit(man, action="minimum_loop", action_params={"mission_id": "OAC-011"})
    q.transition(man["task_id"], "QUEUED")
    claimed = q.claim_next("owner-a", lease_seconds=30)
    token_a = claimed["dispatch_claim"]["token"]
    q.transition(man["task_id"], "RUNNING", _claim_token=token_a)

    rec = receipts.issue(
        mission_id="OAC-011", microtask_id="OAC-011-C1", spec_sha256="a" * 64, tests_sha256="b" * 64,
        oracle_sha256="c" * 64, attempt=1, author="agent-a", impl_msg_id="m1", code_sha256="d" * 64,
        test_result_sha256="e" * 64, oracle_result_sha256="f" * 64, reviewer="agent-b", review_msg_id="m2",
        review_verdict="APPROVE", claim_token_sha256=receipts.digest(token_a.encode()))
    receipts.verify(rec, expected={"attempt": 1, "claim_token_sha256": receipts.digest(token_a.encode()), "code_sha256": "d" * 64})

    cp = loop.Checkpoint(man["task_id"])
    cp.data["state"] = {"attempt": 1, "code": "child-1", "active_child": "OAC-011-C1",
                        "dependency_receipts": {"OAC-011-C1": {"outcome": "VERIFIED_TRAINING", "receipt_mac": rec["mac"],
                                                               "code_sha256": "d" * 64, "attempt": 1,
                                                               "claim_token_sha256": rec["claim_token_sha256"]}}}
    cp.save()
    interrupted = loop.Checkpoint(man["task_id"])
    restored = interrupted.data["state"]["dependency_receipts"]["OAC-011-C1"]["receipt_mac"] == rec["mac"]

    expired = dict(claimed["dispatch_claim"], lease_expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
    q.transition(man["task_id"], "RUNNING", _expected_claim_token=token_a, dispatch_claim=expired)
    token_b = "b" * 32
    taken = q.transition(man["task_id"], "RUNNING", _expected_claim_token=token_a,
                         dispatch_claim={"owner_id": "owner-b", "token": token_b,
                                         "claimed_at": datetime.now(timezone.utc).isoformat(),
                                         "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat(),
                                         "takeover_of": token_a})
    common.append_jsonl(state / "recovery_lineage.jsonl", {
        "event": "CLAIM_TAKEOVER", "mission_id": "OAC-011",
        "previous_claim_sha256": receipts.digest(token_a.encode()),
        "current_claim_sha256": receipts.digest(token_b.encode())})
    old_refused = False
    try:
        q.assert_claim(man["task_id"], token_a)
    except AssertionError:
        old_refused = True
    new_ok = q.assert_claim(man["task_id"], token_b)["dispatch_claim"]["token"] == token_b
    lineage = loop._recovery_lineage_ok("OAC-011", receipts.digest(token_a.encode()), receipts.digest(token_b.encode()))
    recon = loop.reconcile_after_interrupt("OAC-011")
    report = {
        "run_id": run_id,
        "dependency_receipt_verified": True,
        "interrupted_and_restored": restored,
        "old_claim_refused": old_refused,
        "new_claim_accepted": bool(new_ok),
        "takeover_token": taken["dispatch_claim"]["token"] == token_b,
        "recovery_lineage": lineage,
        "duplicate_commits": recon.get("duplicate_commits"),
        "reconcile": recon,
        "independent_confirmation": {"reviewer": "agent-b", "native_vegeta": loop.native_review_status()},
        "inferences": 0,
        "premium_calls": 0,
        "wall_s": round(time.monotonic() - t0, 3),
        "kind": "DETERMINISTIC_ISOLATED_PROOF",
        "native_proofs": "NOT_FORCED",
    }
    path = out / "dependent_report.json"
    report["report_path"] = str(path)
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    report["report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    ok = restored and old_refused and new_ok and lineage and not recon.get("duplicate_commits")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
