"""Rules for a streaming desktop turn. Partial text is not a completed reply."""
from __future__ import annotations

DIAG_KEYS = (
    "ts", "request_id", "state", "reason", "partial", "elapsed_ms",
    "token_events", "error_class", "reply_chars",
)
_CLOSED = {"TIMEOUT", "INTERRUPTED", "ERROR"}


def classify_client_end(*, user_cancel: bool, server_state: str | None,
                        server_reason: str | None, error_class: str | None,
                        saw_done: bool) -> dict:
    """A cancel the user did not request keeps its own cause."""
    if user_cancel:
        return {"state": "CANCELLED", "reason": "USER_CANCEL", "partial": True}
    if saw_done and server_state == "COMPLETED":
        return {"state": "COMPLETED", "reason": server_reason or "MODEL_DONE", "partial": False}
    if server_state == "TIMEOUT":
        return {"state": "TIMEOUT", "reason": server_reason or "DEADLINE", "partial": True}
    if server_state == "ERROR":
        return {"state": "ERROR", "reason": server_reason or "UNKNOWN", "partial": True}
    if server_state == "CANCELLED":
        return {"state": "INTERRUPTED", "reason": "UNREQUESTED_CANCEL", "partial": True}
    if error_class in {"TimeoutError", "timeout"}:
        return {"state": "TIMEOUT", "reason": "SOCKET_TIMEOUT", "partial": True}
    if error_class == "JSONDecodeError":
        return {"state": "ERROR", "reason": "PARSE_ERROR", "partial": True}
    if error_class:
        return {"state": "INTERRUPTED", "reason": error_class, "partial": True}
    if not saw_done:
        return {"state": "INTERRUPTED", "reason": "UPSTREAM_EOF", "partial": True}
    return {"state": "ERROR", "reason": server_reason or "UNKNOWN", "partial": True}


def visible_prefix(item: dict) -> str:
    state = item.get("state")
    reason = item.get("reason") or "UNKNOWN"
    if state == "CANCELLED" and item.get("partial"):
        return "[interrotta] "
    if state == "TIMEOUT":
        return f"[tempo scaduto: {reason}] "
    if state in _CLOSED and item.get("partial"):
        return f"[chiusura: {reason}] "
    return ""


def public_diag(record: dict) -> dict:
    """Keep codes and counts. Drop reply text, prompts, and tokens."""
    return {key: record[key] for key in DIAG_KEYS if key in record}


def settle_turn(history: list, *, request_id: str, text: str, status: str,
                completed_ids: set[str], reason: str | None = None) -> dict:
    if request_id in completed_ids:
        return {"history": history, "completed_ids": completed_ids, "stored": "duplicate_ignored",
                "state": "DUPLICATE"}
    if status == "TIMEOUT":
        history.append({
            "role": "assistant", "text": text, "state": "TIMEOUT", "partial": True,
            "request_id": request_id, "reason": reason or "DEADLINE",
        })
        completed_ids.add(request_id)
        return {"history": history, "completed_ids": completed_ids, "stored": "partial",
                "state": "TIMEOUT"}
    if status == "CANCELLED" or status in _CLOSED:
        history.append({
            "role": "assistant", "text": text, "state": status, "partial": True,
            "request_id": request_id,
            "reason": reason or ("USER_CANCEL" if status == "CANCELLED" else "UNKNOWN"),
        })
        return {"history": history, "completed_ids": completed_ids, "stored": "partial",
                "state": status}
    if status == "COMPLETED" and text.strip():
        item = {
            "role": "assistant", "text": text, "state": "COMPLETED", "partial": False,
            "request_id": request_id,
        }
        if reason:
            item["reason"] = reason
        history.append(item)
        completed_ids.add(request_id)
        return {"history": history, "completed_ids": completed_ids, "stored": "final",
                "state": "COMPLETED"}
    return {"history": history, "completed_ids": completed_ids, "stored": "empty",
            "state": status}
