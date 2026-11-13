"""A decision stays pending until the owner confirms it. Documents are not imported."""
from __future__ import annotations


def propose_decision(*, decision_id: str, summary: str, reason: str,
                     alternatives: list[str] | None = None) -> dict:
    if not decision_id or not summary:
        return {"ok": False, "written": False, "verification": "UNKNOWN",
                "reason": "MISSING_FIELDS"}
    return {
        "ok": True, "written": False, "verification": "PENDING",
        "decision_id": decision_id, "summary": summary, "reason": reason or "UNKNOWN",
        "approved_by": None, "alternatives": list(alternatives or []),
        "evidence": [], "imported_documents": False, "personal_memory": False,
    }


def confirm_decision(proposal: dict, *, confirmed: bool, approver: str) -> dict:
    if not confirmed or not approver.strip():
        return {**proposal, "written": False, "verification": "PENDING",
                "reason": "OWNER_CONFIRMATION_REQUIRED"}
    if proposal.get("imported_documents") or proposal.get("personal_memory"):
        return {"ok": False, "written": False, "verification": "UNKNOWN",
                "reason": "DOCUMENT_IMPORT_REFUSED"}
    return {**proposal, "ok": True, "written": True, "verification": "CONFIRMED",
            "approved_by": approver, "imported_documents": False, "personal_memory": False}
