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


def write_receipt(service, assessment):
    """Record RESULT_DELIVERED for this task. It does not choose a conversation slot."""
    if not assessment.get("persisted") or assessment.get("reason") == "CONFLICT":
        return {**assessment, "delivered": False}
    existing = _events(service, assessment["task_id"], "RESULT_DELIVERED")
    previous = _summary_of(existing)
    if previous and previous != assessment["summary"]:
        return {**assessment, "delivered": False, "reason": "CONFLICT",
                "result_delivered": len(existing), "owner_acknowledged": False}
    if not existing:
        service.ledger.append("RESULT_DELIVERED", assessment["task_id"], {
            "conversation_id": assessment["conversation_id"], "channel": "LEDGER",
            "summary": assessment["summary"],
        }, actor="jarvis_service")
    return {**assessment, "delivered": True,
            "reason": "DELIVERED" if not existing else "REPLAY",
            "result_delivered": len(_events(service, assessment["task_id"], "RESULT_DELIVERED")),
            "owner_acknowledged": False}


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
    return write_receipt(service, assessment)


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
        ready = [item for item in persisted if item.get("persisted") and item.get("reason") != "CONFLICT"]
        for item in persisted:
            if item not in ready:
                notices.append({**item, "delivered": False})
                continue
            if len(ready) == 1:
                notices.append(deliver_notice(service, item))
            else:
                notices.append(write_receipt(service, item))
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


def assess_review_required(service, record):
    """Read-only review projection; never an attestation of delivery or approval."""
    packet = record.get("result_packet") or {}
    verifier = packet.get("verifier") or {}
    # Only an explicitly unverified successful worker completion is admitted.
    # Failed verifications and other states retain their existing handling.
    if (record.get("state") != "COMPLETED"
            or packet.get("decision") != "COMPLETED"
            or packet.get("confidence") != "UNKNOWN"
            or verifier.get("ran") is not False
            or verifier.get("passed") is not False
            or not _events(service, record.get("task_id"), "TASK_COMPLETED")):
        return None
    identity = _identity(service, record)
    params = record.get("action_params") or {}
    if not identity or str(params.get("user_id") or "") != identity[1]:
        return None
    # Do not expose arbitrary producer output as verified, or invent a result.
    return {"task_id": record["task_id"], "conversation_id": identity[0],
            "user_id": identity[1], "review_status": "REVIEW_REQUIRED",
            "summary": "REVIEW_REQUIRED: esecuzione dichiarata completata; verifica indipendente non eseguita.",
            "confidence": "UNKNOWN", "verifier_passed": False,
            "persisted": True, "presented": True, "technical_receipt": None,
            "owner_acknowledged": False}


def present_conversation(service, message):
    """List verified results and separate review-required status records.

    This is the conversational projection, not a rendered desktop or Control
    Center screen. owner_acknowledged stays false: nothing here attests that
    the Owner looked at it.
    """
    conversation_id = message["conversation_id"]
    user_id = str(message["user_id"])
    if service.conversation_store.freshness(conversation_id) != "active":
        return {"consumer": "conversational_projection", "visualized": False,
                "status": "RESULT_UNAVAILABLE", "reason": "STALE_OR_MISSING",
                "items": [], "owner_acknowledged": False, "model_calls": 0}
    stored = str(service.conversation_store.get(conversation_id).get("user_id") or "")
    if stored != user_id:
        return {"consumer": "conversational_projection", "visualized": False,
                "status": "RESULT_UNAVAILABLE", "reason": "IDENTITY",
                "items": [], "owner_acknowledged": False, "model_calls": 0}
    items = []
    records = sorted(service.queue.list_all(), key=lambda record: record.get("task_id") or "")
    for record in records:
        assessment = assess_notice(service, record)
        if not assessment["eligible"] or assessment["conversation_id"] != conversation_id:
            review = assess_review_required(service, record)
            if review and review["conversation_id"] == conversation_id and review["user_id"] == user_id:
                items.append(review)
            continue
        receipts = _events(service, assessment["task_id"], "RESULT_DELIVERED")
        shown = _summary_of(receipts) == assessment["summary"]
        if not shown:
            continue
        items.append({
            "task_id": assessment["task_id"], "summary": assessment["summary"],
            "persisted": True, "presented": True, "technical_receipt": "RESULT_DELIVERED",
            "owner_acknowledged": False,
        })
    return {"consumer": "conversational_projection", "visualized": False,
            "status": "PRESENTED", "reason": "PRESENTED", "items": items,
            "owner_acknowledged": False, "model_calls": 0}


def commit_presented(service, watcher) -> int:
    """Move the delivery cursor only through work whose receipt is already stored.

    A verified TASK_COMPLETED without RESULT_DELIVERED stops the prefix, so the
    next read still sees it. poll() is not used here.
    """
    verified = set()
    for record in service.queue.list_all():
        assessment = assess_notice(service, record)
        if assessment["eligible"]:
            verified.add(assessment["task_id"])
    ready = []
    for event in watcher.read_pending():
        event_id = event.get("event_id")
        if not event_id:
            break
        if event.get("event_type") == "TASK_COMPLETED" and event.get("task_id") in verified:
            if not _events(service, event["task_id"], "RESULT_DELIVERED"):
                break
        ready.append(event_id)
    return watcher.commit_through(set(ready))
