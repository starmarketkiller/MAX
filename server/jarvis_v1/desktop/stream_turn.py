"""Rules for a streaming desktop turn. Partial text is not a completed reply."""
from __future__ import annotations


def settle_turn(history: list, *, request_id: str, text: str, status: str,
                completed_ids: set[str]) -> dict:
    if request_id in completed_ids:
        return {"history": history, "completed_ids": completed_ids, "stored": "duplicate_ignored",
                "state": "DUPLICATE"}
    if status == "CANCELLED":
        history.append({
            "role": "assistant", "text": text, "state": "CANCELLED", "partial": True,
            "request_id": request_id,
        })
        return {"history": history, "completed_ids": completed_ids, "stored": "partial",
                "state": "CANCELLED"}
    if status == "COMPLETED" and text.strip():
        history.append({
            "role": "assistant", "text": text, "state": "COMPLETED", "partial": False,
            "request_id": request_id,
        })
        completed_ids.add(request_id)
        return {"history": history, "completed_ids": completed_ids, "stored": "final",
                "state": "COMPLETED"}
    return {"history": history, "completed_ids": completed_ids, "stored": "empty",
            "state": status}
