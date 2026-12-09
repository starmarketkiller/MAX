"""Synthetic feed used by the local prototype. Nothing here is a live observation."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .feed import project, today_snapshot, widget_preview

NOW = datetime(2026, 11, 13, 21, 0, tzinfo=timezone.utc)


def sources() -> dict:
    return {
        "reports": {"status": "online", "version": "fixture-1"},
        "desktop": {"status": "online", "version": "fixture-1"},
        "queue": {"status": "offline", "version": "absent"},
        "ledger": {"status": "UNKNOWN", "version": "absent"},
    }


def _event(**overrides) -> dict:
    base = {
        "schema_version": 1,
        "task_id": None,
        "run_id": None,
        "source_version": "fixture-1",
        "severity": "normal",
        "evidence_level": "synthetic",
        "evidence_ref": "fixture:row",
        "requires_user_action": False,
        "action_type": "none",
        "permissions_scope": ["read"],
        "is_stale": False,
        "limitations": ["Riga di fixture. Non arriva da un servizio live."],
        "next_action": "Nessuna azione dal telefono.",
    }
    base.update(overrides)
    return base


def raw_events() -> list[dict]:
    return [
        _event(event_id="evt-critical", event_type="notification", project_id="NEXUS",
               source_id="reports", occurred_at="2026-11-13T20:30:00+00:00",
               observed_at="2026-11-13T20:40:00+00:00", title="Controllo di sicurezza fermo",
               summary="Una prova etichettata come verificata segnala un controllo critico.",
               status="BLOCKED", severity="critical", evidence_level="real",
               evidence_ref="fixture:security-01", next_action="Leggere il rapporto sul computer."),
        _event(event_id="evt-critical", event_type="notification", project_id="NEXUS",
               source_id="desktop", occurred_at="2026-11-13T20:35:00+00:00",
               observed_at="2026-11-13T20:45:00+00:00",                title="Duplicato più debole",
               summary="La stessa segnalazione arriva anche dal desktop, con evidenza sintetica.",
               status="BLOCKED", severity="critical", evidence_level="synthetic",
               evidence_ref="fixture:security-01-dup"),
        _event(event_id="evt-decision", event_type="decision", project_id="JARVIS",
               task_id="task-decision-01", source_id="desktop",
               occurred_at="2026-11-13T20:00:00+00:00", observed_at="2026-11-13T20:10:00+00:00",
               title="Proposta in attesa del proprietario",
               summary="La proposta è nel feed. Il telefono non può approvarla.",
               status="WAITING_APPROVAL", severity="high", evidence_level="real",
               evidence_ref="fixture:decision-01", requires_user_action=True, action_type="proposal",
               next_action="Decidere sul computer. Questo schermo non invia l'approvazione."),
        _event(event_id="evt-blocked", event_type="task", project_id="NEXUS",
               task_id="task-blocked-01", run_id="run-blocked-01", source_id="reports",
               occurred_at="2026-11-13T19:00:00+00:00", observed_at="2026-11-13T19:10:00+00:00",
               title="Task bloccata sul rapporto",
               summary="Il blocco è etichettato come verificato nella fixture.",
               status="BLOCKED", severity="high", evidence_level="real",
               evidence_ref="fixture:task-blocked-01"),
        _event(event_id="evt-done", event_type="task", project_id="NEXUS",
               task_id="task-done-01", run_id="run-done-01", source_id="reports",
               occurred_at="2026-11-13T18:00:00+00:00", observed_at="2026-11-13T18:05:00+00:00",
               title="Task completata e verificata",
               summary="Il completamento ha un riferimento di fixture, non la sola dichiarazione di un agente.",
               status="COMPLETED", evidence_level="real", evidence_ref="fixture:task-done-01"),
        _event(event_id="evt-agent-claim", event_type="agent", project_id="JARVIS",
               source_id="desktop", occurred_at="2026-11-13T17:00:00+00:00",
               observed_at="2026-11-13T17:05:00+00:00", title="Agente che dichiara il completamento",
               summary="La dichiarazione dell'agente non basta. Manca una prova verificata.",
               status="COMPLETED", evidence_level="synthetic", evidence_ref="fixture:agent-claim-01"),
        _event(event_id="evt-offline", event_type="task", project_id="NEXUS",
               task_id="task-offline-01", source_id="queue",
               occurred_at="2026-11-13T20:50:00+00:00", observed_at="2026-11-13T20:55:00+00:00",
               title="Task dalla coda non raggiungibile",
               summary="La coda risulta offline. Lo stato mostrato è OFFLINE.",
               status="QUEUED", evidence_ref="fixture:queue-01"),
        _event(event_id="evt-agent-run", event_type="agent", project_id="JARVIS",
               source_id="desktop", occurred_at="2026-11-13T16:00:00+00:00",
               observed_at="2026-11-13T16:05:00+00:00", title="Agente indicato come attivo",
               summary="Etichetta sintetica. Non entra nel conteggio degli agenti osservati.",
               status="RUNNING", evidence_ref="fixture:agent-run-01"),
        _event(event_id="evt-unknown", event_type="project_status", project_id="NEXUS",
               source_id="ledger", occurred_at="2026-11-13T15:00:00+00:00",
               observed_at="2026-11-13T15:05:00+00:00", title="Stato progetto senza registro",
               summary="Il registro non è osservabile. Lo stato mostrato è UNKNOWN.",
               status="CREATED", evidence_level="unverified", evidence_ref="fixture:ledger-01"),
        _event(event_id="evt-stale", event_type="report", project_id="NEXUS",
               source_id="reports", occurred_at="2026-11-08T10:00:00+00:00",
               observed_at="2026-11-08T10:00:00+00:00", title="Rapporto di cinque giorni fa",
               summary="La fonte è online, ma l'osservazione è più vecchia di 48 ore.",
               status="COMPLETED", evidence_level="partial", evidence_ref="fixture:report-stale-01"),
        _event(event_id="evt-opportunity", event_type="opportunity", project_id="NEXUS",
               source_id="reports", occurred_at="2026-11-13T14:00:00+00:00",
               observed_at="2026-11-13T14:05:00+00:00", title="Opportunita informativa",
               summary="Informazione a bassa priorita. Non richiede una decisione.",
               status="CREATED", severity="info", evidence_ref="fixture:opportunity-01"),
    ]


def demo_feed() -> dict:
    feed = project(raw_events(), sources=sources(), now=NOW)
    feed["generated_at"] = NOW.isoformat(timespec="seconds")
    feed["today"] = today_snapshot(feed)
    feed["widget"] = widget_preview(feed)
    feed["voice"] = {"available": False,
                     "note": "La voce non è disponibile. La chat testuale resta sul computer."}
    return feed


def write_feed(path: Path) -> dict:
    payload = demo_feed()
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload
