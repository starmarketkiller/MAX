"""WF-06 / item 3: what an interrupted mission IS, reading only the original queue and ledger. This module decides nothing and executes nothing.

Four distinct states, never merged:
  WAITING_RESOURCE         the task was parked by the NonBlockingPolicy for a resource; the canonical probe resumes it when the resource allows.
  INTERRUPTED_RETRY_ALLOWED the execution stopped in flight and the action is one whose only possible effect is inside a throw-away workspace or is
                           read-only, with no effect recorded. A retry is PERMITTED; it is never started here (automatic is always False).
  UNCERTAIN_EFFECT         the execution stopped in flight and an effect may or may not have happened (or the action is not known to be effect-free):
                           NO automatic repetition, a person or a reconciler with proof decides.
  VERIFIED_RESULT          COMPLETED with durable evidence.
  IN_FLIGHT_UNVERIFIED     still RUNNING and not confirmed orphaned by the original recovery: possibly alive. Never retried, never released.
Anything else is NOT_INTERRUPTED. The in-flight RUNNING -> BLOCKED(ORPHANED_RUNNING_AFTER_RESTART) transition is the ORIGINAL TaskQueue.recover_orphaned_running."""
from __future__ import annotations

WAITING_RESOURCE = "WAITING_RESOURCE"
INTERRUPTED_RETRY_ALLOWED = "INTERRUPTED_RETRY_ALLOWED"
UNCERTAIN_EFFECT = "UNCERTAIN_EFFECT"
VERIFIED_RESULT = "VERIFIED_RESULT"
NOT_INTERRUPTED = "NOT_INTERRUPTED"
IN_FLIGHT_UNVERIFIED = "IN_FLIGHT_UNVERIFIED"

# Actions whose only effect is a result artefact (implement works in a throw-away workspace and applies nothing to any repository; the others read).
EFFECT_FREE_ACTIONS = frozenset({"implement_fix", "knowledge_answer", "propose_fix"})
EFFECT_EVENTS = frozenset({"FILE_CHANGED"})


def _verdict(state, reason, retry_allowed=False):
    return {"state": state, "reason": reason, "retry_allowed": bool(retry_allowed), "automatic": False}


def classify(record, events):
    kinds = [e.get("event_type") for e in events]
    state = record.get("state")
    if state == "COMPLETED":
        has_evidence = bool((record.get("result_packet") or {}).get("artifacts_created"))
        if has_evidence and "TASK_COMPLETED" in kinds:
            return _verdict(VERIFIED_RESULT, "completed with durable evidence")
        return _verdict(UNCERTAIN_EFFECT, "completed without durable evidence or without the completion event")
    block = record.get("block") or {}
    recovery = record.get("recovery") or {}
    if state == "BLOCKED" and block.get("reason") == "RESOURCE" and not recovery:
        return _verdict(WAITING_RESOURCE, "parked for a resource; resumes when the canonical probe allows", retry_allowed=bool(block.get("auto_resume")))
    orphan = recovery.get("classification") == "ORPHANED_RUNNING_AFTER_RESTART"
    if state == "RUNNING" and not orphan:
        # Still RUNNING and never classified by the original orphan recovery: the executor may simply be alive. Interrupted is NOT known (WF-06 fix).
        return _verdict(IN_FLIGHT_UNVERIFIED, "RUNNING and not confirmed orphaned: possibly alive; nothing may be repeated or released from here")
    if orphan:
        if EFFECT_EVENTS & set(kinds) or "TASK_COMPLETED" in kinds:
            return _verdict(UNCERTAIN_EFFECT, "an effect was recorded before the interruption")
        if record.get("action") in EFFECT_FREE_ACTIONS:
            return _verdict(INTERRUPTED_RETRY_ALLOWED, "in flight, effect-free action, no effect recorded", retry_allowed=True)
        return _verdict(UNCERTAIN_EFFECT, "in flight and the action is not known to be effect-free")
    return _verdict(NOT_INTERRUPTED, "state %s" % state)


def recovery_report(queue, ledger, owner_id):
    """Runs the ORIGINAL orphan recovery (fail-closed, only the canonical coordinator may), then classifies every task. Reports; never requeues."""
    recovered = queue.recover_orphaned_running(owner_id)
    out = []
    for task_id, record in sorted(queue._load().items()):
        out.append(dict(classify(record, ledger.read_for_task(task_id)), task_id=task_id, queue_state=record.get("state")))
    return {"recovery_enabled": (queue.last_recovery or {}).get("enabled"), "recovered": list(recovered), "tasks": out}
