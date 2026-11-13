"""Link caller-supplied records. This is not a second ledger or a database."""
from __future__ import annotations


def link_records(records: list[dict]) -> dict:
    nodes = []
    for record in records or []:
        if not isinstance(record, dict) or not record.get("id"):
            continue
        nodes.append({
            "id": record.get("id"),
            "kind": record.get("kind") or "UNKNOWN",
            "ref": record.get("ref") or "UNKNOWN",
            "observed_at": record.get("observed_at") or "UNKNOWN",
            "state": record.get("state") or "UNKNOWN",
            "scope": record.get("scope") or "UNKNOWN",
        })
    by_subject: dict[str, list[dict]] = {}
    for node in nodes:
        by_subject.setdefault(str(node["ref"]), []).append(node)
    contradictions = []
    for ref, group in by_subject.items():
        states = {item["state"] for item in group}
        if len(states) > 1:
            contradictions.append({"ref": ref, "states": sorted(states), "ids": [item["id"] for item in group]})
    return {"ok": True, "nodes": nodes, "contradictions": contradictions,
            "stored": False, "database": None}
