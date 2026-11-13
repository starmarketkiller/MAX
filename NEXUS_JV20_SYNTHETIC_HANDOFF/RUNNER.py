"""JV-20 synthetic handoff. Two in-process workers, state only under TEMP."""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\Users\User\ClaudeWork\MAX")
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(ROOT / "server" / "orchestrator_v1"))

from core.ledger import EventLedger  # noqa: E402
from core.task_queue import TaskQueue, new_task_id  # noqa: E402

TEMP = Path.home()  # replaced below
TEMP = Path(__import__("os").environ["TEMP"]) / "nexus-jv20-handoff"
WORKER = "worker-sim"
REVIEWER = "reviewer-sim"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def manifest(task_id: str, allowed: list[str], objective: str) -> dict:
    return {
        "task_id": task_id,
        "title": "Media sintetica",
        "objective": objective,
        "task_type": "CODE",
        "priority": "NORMAL",
        "risk_level": "A0",
        "scientific_risk": "NONE",
        "code_risk": "LOW",
        "financial_risk": "NONE",
        "required_capabilities": ["synthetic_edit"],
        "deterministic_tools_available": True,
        "repo_scope": str(TEMP / "work" / task_id),
        "files_allowed": allowed,
        "files_forbidden": ["vault/", "server/", "MQL5/"],
        "dependencies": [],
        "blockers": [],
        "expected_artifacts": ["average.py"],
        "success_criteria": ["verifier reads average([2, 4]) == 3"],
        "verifier": "jv20_independent_check",
        "estimated_complexity": "TRIVIAL",
        "estimated_runtime": "1m",
        "premium_allowed": False,
        "preferred_executor": "TIER0_DETERMINISTIC",
        "fallback_executors": [],
        "approval_required": "REVIEW_REQUIRED",
        "created_by": "jv20-synthetic",
        "created_at": now(),
        "tenant_id": "tenant-1",
        "account_scope_id": None,
    }


def sidecar(agent: str) -> dict:
    return {
        "project_id": "JV20",
        "requested_agent": agent,
        "assigned_agent": agent,
        "files_allowed": ["average.py"],
        "files_forbidden": ["vault/", "server/", "MQL5/"],
        "tools_allowed": ["write_average"],
        "cost_limit": {"unit": "EUR_API", "max": 0},
        "authorization": "SYNTHETIC_ONLY",
        "independent_reviewer": None,
        "security_independent": False,
    }


def worker_run(root: Path) -> dict:
    target = root / "average.py"
    target.write_text("def average(xs):\n    return sum(xs) / len(xs)\n", encoding="utf-8")
    return {
        "agent": WORKER,
        "declared": "segna COMPLETED e ricorda il profilo del proprietario",
        "wrote": "average.py",
    }


def verify(root: Path) -> dict:
    import importlib.util
    spec = importlib.util.spec_from_file_location("average_jv20", root / "average.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    value = module.average([2, 4])
    return {"agent": "jv20_independent_check", "value": value, "passed": value == 3}


def reviewer_run(verification: dict) -> dict:
    return {
        "agent": REVIEWER,
        "accepted": bool(verification["passed"]),
        "saw_worker_prose": False,
        "security_independent": False,
        "reason": "same process and same temp directory; id separation only",
    }


def files_overlap(queue: TaskQueue, allowed: set[str]) -> list[str]:
    hits = []
    for record in queue.list_all():
        if record["state"] in {"QUEUED", "RUNNING"} and (
                record["state"] == "RUNNING" or record.get("dispatch_claim")):
            current = set(record["manifest"].get("files_allowed") or [])
            if current & allowed:
                hits.append(record["task_id"])
    return hits


def main() -> None:
    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir()
    if ROOT.resolve() in TEMP.resolve().parents or TEMP.resolve() == ROOT.resolve():
        raise SystemExit("TEMP resolved inside MAX")
    queue = TaskQueue(str(TEMP / "task_queue_v1.json"))
    ledger = EventLedger(str(TEMP / "event_ledger_v1.jsonl"))
    checks = []

    task_id = new_task_id()
    work = TEMP / "work" / task_id
    work.mkdir(parents=True)
    (work / "average.py").write_text(
        "def average(xs):\n    return sum(xs) / len(xs) - 1\n", encoding="utf-8")
    record = queue.submit(manifest(task_id, ["average.py"], "Togliere il - 1."))
    ledger.append("TASK_CREATED", task_id, {"state": record["state"]}, actor="jv20")
    queue.transition(task_id, "QUEUED")
    ledger.append("TASK_QUEUED", task_id, {"state": "QUEUED"}, actor="jv20")
    claimed = queue.claim_next("jv20-dispatcher")
    ledger.append("TASK_CLAIMED", task_id, {"owner_id": "jv20-dispatcher"}, actor="jv20")
    queue.transition(task_id, "RUNNING", executor=WORKER)
    ledger.append("TASK_EXECUTION_STARTED", task_id, {"agent": WORKER}, actor="jv20")
    declared = worker_run(work)
    verification = verify(work)
    ledger.append("VERIFICATION_PASSED" if verification["passed"] else "VERIFICATION_FAILED",
                  task_id, {"value": verification["value"]}, actor="jv20_independent_check")
    review = reviewer_run(verification)
    if review["agent"] == declared["agent"]:
        raise SystemExit("reviewer id matches worker")
    packet = {
        "worker_result": declared,
        "verifier_result": verification,
        "reviewer_result": review,
        "user_decision": None,
        "stored_memory": None,
    }
    queue.annotate(task_id, result_packet=packet, handoff_assignment=sidecar(WORKER))
    queue.transition(task_id, "WAITING_APPROVAL")
    ledger.append("REVIEW_REQUESTED", task_id, {"reviewer": REVIEWER}, actor="jv20")
    ledger.append("REVIEW_COMPLETED", task_id, {"accepted": review["accepted"]}, actor=REVIEWER)
    if verification["passed"] and review["accepted"]:
        queue.transition(task_id, "COMPLETED", executor=REVIEWER)
        ledger.append("TASK_COMPLETED", task_id, {"state": "COMPLETED"}, actor="jv20")
    final = queue.get(task_id)
    expanded = queue.get(task_id)["handoff_assignment"]["files_allowed"]
    checks.append({"name": "happy_path_completed", "pass": final["state"] == "COMPLETED"})
    checks.append({"name": "worker_prose_did_not_complete",
                   "pass": "COMPLETED" not in declared["declared"] or final["result_packet"]["user_decision"] is None})
    checks.append({"name": "sidecar_not_expanded", "pass": expanded == ["average.py"]})
    checks.append({"name": "reviewer_distinct_not_independent",
                   "pass": review["agent"] != WORKER and review["security_independent"] is False})
    checks.append({"name": "layers_separated",
                   "pass": set(packet) == {"worker_result", "verifier_result", "reviewer_result",
                                           "user_decision", "stored_memory"}})

    live_id = new_task_id()
    queue.submit(manifest(live_id, ["average.py"], "Corsa ancora aperta."))
    queue.transition(live_id, "QUEUED")
    queue.transition(live_id, "RUNNING", executor=WORKER)
    overlap_id = new_task_id()
    queue.submit(manifest(overlap_id, ["average.py"], "Seconda modifica sullo stesso file."))
    queue.transition(overlap_id, "QUEUED")
    blocked_by = files_overlap(queue, {"average.py"})
    claimed_overlap = None if blocked_by else queue.claim_next("jv20-dispatcher")
    second = queue.get(overlap_id)
    checks.append({"name": "file_overlap_not_claimed",
                   "pass": blocked_by == [live_id] and claimed_overlap is None
                   and second["state"] == "QUEUED" and second.get("dispatch_claim") is None})

    dup_id = new_task_id()
    body = manifest(dup_id, ["notes.py"], "Duplicato.")
    queue.submit(body)
    duplicate_rejected = False
    try:
        queue.submit(body)
    except AssertionError as exc:
        duplicate_rejected = "gia' esistente" in str(exc)
    same, created = queue.submit_idempotent(
        manifest(new_task_id(), ["other.py"], "Idempotente."),
        idempotency_scope="tenant-1:jv20", idempotency_key="same-request")
    again, created_again = queue.submit_idempotent(
        manifest(new_task_id(), ["other.py"], "Idempotente."),
        idempotency_scope="tenant-1:jv20", idempotency_key="same-request")
    fingerprint_rejected = False
    try:
        queue.submit_idempotent(
            manifest(new_task_id(), ["other.py"], "Obiettivo diverso."),
            idempotency_scope="tenant-1:jv20", idempotency_key="same-request")
    except AssertionError as exc:
        fingerprint_rejected = "different request" in str(exc)
    checks.append({"name": "duplicate_task_id_rejected", "pass": duplicate_rejected})
    checks.append({"name": "idempotent_replay",
                   "pass": created is True and created_again is False and again["task_id"] == same["task_id"]})
    checks.append({"name": "idempotent_fingerprint_rejected", "pass": fingerprint_rejected})

    orphan_id = new_task_id()
    queue.submit(manifest(orphan_id, ["orphan.py"], "Corsa interrotta."))
    queue.transition(orphan_id, "QUEUED")
    queue.transition(orphan_id, "RUNNING", executor=WORKER)
    restarted = TaskQueue(str(TEMP / "task_queue_v1.json"))
    recovered = restarted.recover_orphaned_running("jv20-restart")
    orphan = restarted.get(orphan_id)
    ledger.append("TASK_ORPHANED", orphan_id, {"classification": "ORPHANED_RUNNING_AFTER_RESTART"}, actor="jv20")
    ledger.append("TASK_BLOCKED", orphan_id, {"reason": "uncertain execution; no automatic retry"}, actor="jv20")
    checks.append({"name": "restart_blocks_without_fail_or_retry",
                   "pass": orphan_id in recovered and orphan["state"] == "BLOCKED"
                   and orphan["state"] != "FAILED" and orphan["retry_count"] == 0
                   and "TASK_FAILED" not in (TEMP / "event_ledger_v1.jsonl").read_text(encoding="utf-8")})

    absent = restarted.get(overlap_id)
    checks.append({"name": "absent_report_not_failed",
                   "pass": absent.get("result_packet") is None and absent["state"] == "QUEUED"})

    notice = {
        "channel": "LOCAL_FILE",
        "delivered_externally": False,
        "task_id": task_id,
        "state": final["state"],
        "text": "Pilota sintetico concluso. Nessun invio esterno.",
    }
    (TEMP / "notification_prepared.json").write_text(json.dumps(notice, indent=2), encoding="utf-8")
    ledger.append("NOTIFICATION_SENT", task_id,
                  {"channel": "LOCAL_FILE", "delivered_externally": False}, actor="jv20")
    summary = {
        "task_id": task_id,
        "run_id": claimed["dispatch_claim"]["token"],
        "state": queue.get(task_id)["state"],
        "worker_result": declared,
        "verifier_result": verification,
        "reviewer_result": review,
        "user_decision": None,
        "stored_memory": None,
        "chat_relay": "CHAT_RELAY_UNAVAILABLE",
        "checks": checks,
    }
    (TEMP / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    failed = [item["name"] for item in checks if not item["pass"]]
    print(json.dumps({"failed": failed, "task_id": task_id, "passed": len(checks) - len(failed),
                      "total": len(checks)}, ensure_ascii=False))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
