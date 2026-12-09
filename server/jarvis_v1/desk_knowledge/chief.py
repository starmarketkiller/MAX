"""Operational brief from the authorized index. It is not a live NEXUS status."""
from __future__ import annotations

from jarvis_v1.knowledge_pilot.consciousness import decisions
from jarvis_v1.knowledge_pilot.query import next_unlock, tasks


def brief(index: dict) -> dict:
    if not index or not index.get("facts"):
        return {"state": "UNKNOWN", "live": False, "activities": [], "blocks": [],
                "pending_decisions": [], "next_step": "UNKNOWN", "sources": [],
                "updated_at": "UNKNOWN"}
    grouped = tasks(index)["groups"]
    pending = []
    for item in decisions():
        if item.get("verification") == "PENDING":
            pending.append({"id": item["decision_id"], "summary": item["summary"],
                            "reason": item["reason"], "state": "PENDING", "source": "wave08-authorization"})
    sources = list(index.get("sources") or [])
    updated = max((item["stated_on"] for item in sources), default="UNKNOWN")
    return {
        "state": "HISTORICAL",
        "live": False,
        "activities": grouped["partial"] + grouped["not_started"],
        "completed": grouped["completed"],
        "blocks": grouped["blocked"],
        "pending_decisions": pending,
        "next_step": next_unlock(index)["answer"],
        "sources": [{"id": item["id"], "version": item["git"][:12], "sha256": item["sha256"][:12],
                     "observed_at": item["stated_on"]} for item in sources],
        "updated_at": updated,
        "current": False,
    }
