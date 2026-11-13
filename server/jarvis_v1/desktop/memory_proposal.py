"""A memory change waits for the owner. Chat history is not memory."""
from __future__ import annotations

from .profile_store import CATEGORIES


def propose(category: str, value: str) -> dict:
    if category not in CATEGORIES:
        return {"ok": False, "written": False, "reason": "UNKNOWN_CATEGORY",
                "verification": "UNKNOWN"}
    return {"ok": True, "written": False, "category": category, "value": value,
            "verification": "PENDING", "reason": "OWNER_CONFIRMATION_REQUIRED"}


def confirm(store, proposal: dict, *, confirmed: bool) -> dict:
    if not confirmed:
        return {**proposal, "written": False, "verification": "PENDING",
                "reason": "OWNER_CONFIRMATION_REQUIRED"}
    if proposal.get("category") not in CATEGORIES:
        return {"ok": False, "written": False, "reason": "UNKNOWN_CATEGORY",
                "verification": "UNKNOWN"}
    profile = store.save_category(proposal["category"], proposal.get("value"))
    item = profile["categories"][proposal["category"]]
    return {"ok": True, "written": True, "category": proposal["category"],
            "verification": item["verification"], "reason": "OWNER_CONFIRMED"}
