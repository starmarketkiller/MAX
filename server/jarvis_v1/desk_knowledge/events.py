"""Project the brief into the existing mobile feed schema. Not a second ledger."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from jarvis_v1.mobile.feed import project

from .chief import brief


def _event(event_id: str, event_type: str, title: str, summary: str, *,
           occurred_at: str, status: str, action: bool) -> dict:
    return {
        "event_id": event_id,
        "schema_version": 1,
        "event_type": event_type,
        "project_id": "JARVIS",
        "source_id": "wave08-index",
        "source_version": "b605388",
        "occurred_at": occurred_at,
        "observed_at": occurred_at,
        "title": title,
        "summary": summary,
        "status": status,
        "severity": "normal",
        "evidence_level": "unverified",
        "evidence_ref": "wave08-four-sources",
        "requires_user_action": action,
        "action_type": "review" if action else "none",
        "permissions_scope": ["read"],
        "is_stale": False,
        "limitations": ["Rapporto storico. Non è lo stato live."],
        "next_action": "Nessuna azione automatica.",
    }


def feed_from_index(index: dict, *, now: datetime | None = None) -> dict:
    report = brief(index)
    moment = now or datetime.now(timezone(timedelta(hours=1)))
    occurred = report["updated_at"] if report["updated_at"] != "UNKNOWN" else "2026-11-13T17:40:55+01:00"
    raw = [
        _event("w09-status", "project_status", "Stato documentato",
               "Le attività note arrivano dal registro storico. Nessuna è stata rimisurata.",
               occurred_at=occurred, status="UNKNOWN", action=False),
        _event("w09-next", "report", "Prossimo passo documentato",
               "Il rapporto più recente indica il collaudo manuale della finestra.",
               occurred_at=occurred, status="UNKNOWN", action=True),
    ]
    for item in report["pending_decisions"]:
        raw.append(_event(
            "w09-" + item["id"].lower(), "decision", item["id"], item["summary"],
            occurred_at=occurred, status="PROPOSED", action=True,
        ))
    sources = {"wave08-index": {"status": "UNKNOWN", "version": "b605388"}}
    projected = project(raw, sources=sources, now=moment)
    projected["live_services"] = False
    projected["second_ledger"] = False
    return projected
