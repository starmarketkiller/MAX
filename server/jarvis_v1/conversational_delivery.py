"""Place one verified completion into the conversation that created it.

The notice uses NotificationEngine and the existing ledger events
NOTIFICATION_SENT and RESULT_DELIVERED. Neither event means the Owner
has read the message. Replay in one process does not append a second
logical notice. Two overlapping writers are not prevented: the ledger
has no unique constraint, so this is not an exactly-once guarantee.
"""
from __future__ import annotations

from jarvis_v1.notifications import LEVELS
from jarvis_v1.task_result_view import build_task_result


def _events(service, task_id, event_type):
    return [event for event in service.ledger.read_all()
            if event.get("task_id") == task_id and event.get("event_type") == event_type]


def _summary_of(events):
    for event in events:
        summary = (event.get("payload") or {}).get("summary")
        if summary:
            return summary
    return None


def _identity(service, record):
    params = record.get("action_params") or {}
    conversation_id = params.get("conversation_id")
    if not conversation_id or service.conversation_store.freshness(conversation_id) != "active":
        return None
    stored = str(service.conversation_store.get(conversation_id).get("user_id") or "")
    task_user = params.get("user_id")
    if not stored or (task_user is not None and str(task_user) != stored):
        return None
    return conversation_id, stored


def assess_notice(service, record):
    """A candidate is a verified completion already present on the ledger."""
    task_id = record.get("task_id")
    verifier = (record.get("result_packet") or {}).get("verifier") or {}
    completed = record.get("state") == "COMPLETED" and verifier.get("passed") is True
    on_ledger = bool(_events(service, task_id, "TASK_COMPLETED"))
    identity = _identity(service, record) if completed and on_ledger else None
    allowed = bool(identity) and service.should_notify(task_id, "COMPLETED")
    view = build_task_result(service.queue, record) if allowed else None
    summary = (view or {}).get("summary") or ""
    return {
        "task_id": task_id,
        "eligible": bool(allowed and summary),
        "conversation_id": identity[0] if identity else None,
        "user_id": identity[1] if identity else None,
        "summary": summary,
        "state": record.get("state"),
        "verifier_passed": verifier.get("passed"),
        "task_completed_on_ledger": on_ledger,
        "owner_acknowledged": False,
    }


def persist_notice(service, engine, assessment):
    """Generate and persist one ledger notice. Telegram is not a channel here."""
    if not assessment["eligible"]:
        return {**assessment, "persisted": False, "generated": False, "reason": "NOT_ELIGIBLE"}
    if LEVELS["INFO"] >= LEVELS[engine.minimum_telegram]:
        return {**assessment, "persisted": False, "generated": False, "reason": "TELEGRAM_NOT_USED"}
    existing = [event for event in _events(service, assessment["task_id"], "NOTIFICATION_SENT")
                if (event.get("payload") or {}).get("channel") == "LEDGER"]
    previous = _summary_of(existing)
    if previous and previous != assessment["summary"]:
        return {**assessment, "persisted": False, "generated": False, "reason": "CONFLICT",
                "notification_sent": len(existing)}
    if not existing:
        engine.notify("INFO", assessment["user_id"], {
            "task_id": assessment["task_id"],
            "conversation_id": assessment["conversation_id"],
            "summary": assessment["summary"],
        })
    return {**assessment, "persisted": True, "generated": not existing,
            "notification_sent": len(_events(service, assessment["task_id"], "NOTIFICATION_SENT")),
            "reason": "REPLAY" if existing else "PERSISTED"}


def deliver_notice(service, assessment):
    """Write the one unambiguous result into the conversation, then record it."""
    if not assessment.get("persisted") or assessment.get("reason") == "CONFLICT":
        return {**assessment, "delivered": False}
    conversation_id = assessment["conversation_id"]
    task_id = assessment["task_id"]
    summary = assessment["summary"]
    current = service.conversation_store.get(conversation_id)
    if current.get("last_result") not in (None, "", summary):
        return {**assessment, "delivered": False, "reason": "CONFLICT"}
    if current.get("last_result") != summary or current.get("last_task_id") != task_id:
        service.conversation_store.update(
            conversation_id, last_result=summary, last_task_id=task_id,
            last_view="RESULT", user_id=assessment["user_id"])
    existing = _events(service, task_id, "RESULT_DELIVERED")
    previous = _summary_of(existing)
    if previous and previous != summary:
        return {**assessment, "delivered": True, "reason": "CONFLICT",
                "result_delivered": len(existing)}
    if not existing:
        service.ledger.append("RESULT_DELIVERED", task_id, {
            "conversation_id": conversation_id, "channel": "LEDGER", "summary": summary,
        }, actor="jarvis_service")
    return {**assessment, "delivered": True, "reason": "DELIVERED" if not existing else "REPLAY",
            "result_delivered": len(_events(service, task_id, "RESULT_DELIVERED")),
            "owner_acknowledged": False}


def deliver_verified_notices(service, engine):
    """One pass. It does not start a service and does not call a model."""
    grouped = {}
    refused = []
    for record in service.queue.list_all():
        assessment = assess_notice(service, record)
        if not assessment["eligible"]:
            refused.append({**assessment, "persisted": False, "delivered": False,
                            "generated": False, "reason": "NOT_ELIGIBLE"})
            continue
        grouped.setdefault(assessment["conversation_id"], []).append((record, assessment))
    notices = list(refused)
    for items in grouped.values():
        persisted = [persist_notice(service, engine, assessment) for _record, assessment in items]
        if len(persisted) != 1:
            notices.extend({**item, "delivered": False, "reason": "AMBIGUOUS"} for item in persisted)
            continue
        notices.append(deliver_notice(service, persisted[0]))
    return {"notices": notices, "owner_acknowledged": False, "exactly_once": False, "model_calls": 0}


def read_delivered_notice(service, message):
    """Read the notice already stored for this identity. No new notice is written."""
    conversation_id = message["conversation_id"]
    user_id = str(message["user_id"])
    if service.conversation_store.freshness(conversation_id) != "active":
        return {"status": "RESULT_UNAVAILABLE", "reason": "STALE_OR_MISSING",
                "owner_acknowledged": False, "model_calls": 0}
    stored = str(service.conversation_store.get(conversation_id).get("user_id") or "")
    if stored != user_id:
        return {"status": "RESULT_UNAVAILABLE", "reason": "IDENTITY",
                "owner_acknowledged": False, "model_calls": 0}
    eligible = []
    for record in service.queue.list_all():
        assessment = assess_notice(service, record)
        if assessment["eligible"] and assessment["conversation_id"] == conversation_id:
            eligible.append(assessment)
    if len(eligible) != 1:
        return {"status": "AMBIGUOUS", "reason": "AMBIGUOUS", "mission_count": len(eligible),
                "summary": f"In questa conversazione ci sono {len(eligible)} missioni verificate. "
                           "Non ne consegno una.",
                "owner_acknowledged": False, "model_calls": 0}
    current = service.conversation_store.get(conversation_id)
    if current.get("last_result") != eligible[0]["summary"]:
        return {"status": "NOT_DELIVERED", "reason": "NOT_DELIVERED",
                "owner_acknowledged": False, "model_calls": 0}
    return {"status": "DELIVERED", "reason": "DELIVERED", "summary": current.get("last_result"),
            "task_id": eligible[0]["task_id"], "owner_acknowledged": False, "model_calls": 0}
