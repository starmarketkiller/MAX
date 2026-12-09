"""Five status questions, decisions, and contradictions from the pilot index."""
from __future__ import annotations

from jarvis_v1.awareness.consciousness import answer_questions
from jarvis_v1.awareness.evidence_link import link_records
from jarvis_v1.awareness.project_bridge import accept_report_as_memory
from jarvis_v1.desktop.decision_record import confirm_decision, propose_decision

_LAYERS = ("demonstrated", "reported", "historical", "proposal", "unknown")


def contradictions(index: dict) -> dict:
    """Report dated divergences. Do not pick a winner."""
    claims = {"B-swap": "SWAP_STOPPED", "A-probe": "PROBE_REPORTED"}
    records = []
    for fact in index["facts"]:
        if fact["id"] not in claims:
            continue
        records.append({"id": fact["id"], "kind": fact["kind"], "ref": "gateway.activation",
                        "observed_at": fact["observed_at"], "state": claims[fact["id"]], "scope": "pilot"})
    linked = link_records(records)
    divergence = {
        "subject": "jarvis.streaming_activation",
        "resolved": False,
        "live": False,
        "older": "Il backlog, dopo la Wave 04, tiene lo scambio del gateway fermo e la finestra a risposta intera.",
        "later": "Wave 06, più tardi lo stesso giorno, dichiara un probe riuscito e lascia l'accettazione umana in sospeso.",
        "current": "UNKNOWN",
    }
    return {"link": linked, "divergence": divergence, "invented_resolution": False}


def decisions() -> list[dict]:
    """In-memory decisions. Personal preferences are not imported."""
    pilot = propose_decision(
        decision_id="W08-PILOT",
        summary="Pilota isolato sulle quattro fonti.",
        reason="Autorizzazione esplicita della Wave 08, dopo il controllo di sensibilità.",
        alternatives=["Non leggere i documenti", "Attivare il ponte nel gateway"],
    )
    pilot = confirm_decision(pilot, confirmed=True, approver="owner-wave08-message")
    pilot["source"] = "wave08-authorization"
    pilot["revision"] = "Si riesamina se un file cambia hash o se si chiede il gateway."
    denied = propose_decision(
        decision_id="W08-NO-GATEWAY",
        summary="Non attivare il ponte nel gateway produttivo.",
        reason="L'autorizzazione della Wave 08 lo esclude.",
        alternatives=["Chiamare il gateway produttivo"],
    )
    fifth = propose_decision(
        decision_id="W08-FIFTH-SOURCE",
        summary="Il quinto documento resta non autorizzato.",
        reason="La Wave 08 lo nomina come NON AUTORIZZATO.",
        alternatives=["Aprirlo lo stesso"],
    )
    memory = accept_report_as_memory({"id": "W08-PILOT", "kind": "report"})
    return [pilot, denied, fifth, {"memory": memory}]


def five_questions(index: dict) -> dict:
    demonstrated = [{
        "question": "where", "kind": "attested", "state": "DEMONSTRATED",
        "text": "Quattro file convalidati per hash, senza reparse point. Gateway non contattato.",
        "source": "wave08-pilot", "observed_at": "2026-11-14",
    }]
    reported = [
        {"question": "where", "kind": "report", "state": "REPORTED",
         "text": "Accettazione streaming sospesa; prontezza riportata 3/10; coda dichiarata assente.",
         "source": "A,B,D", "observed_at": "2026-11-13"},
        {"question": "building", "kind": "report", "state": "REPORTED",
         "text": "Streaming desktop, ponte di conoscenza e awareness in sola lettura, radar fermato prima degli account.",
         "source": "A,C,D", "observed_at": "2026-11-13"},
        {"question": "missing", "kind": "report", "state": "REPORTED",
         "text": "Collaudo finestra, coda su disco, agenti installati, autorizzazione provider.",
         "source": "A,C,D", "observed_at": "2026-11-13"},
        {"question": "priority", "kind": "proposal", "state": "PROPOSAL",
         "text": "Il rapporto più recente mette per primo il collaudo manuale della finestra.",
         "source": "A", "observed_at": "2026-11-13T17:40:55+01:00"},
        {"question": "improve", "kind": "proposal", "state": "PROPOSAL",
         "text": "JV-08 propone di ottenere la frase di stato senza alzare i timeout. Il gateway non si tocca in questa wave.",
         "source": "D", "observed_at": "2026-11-13T13:30:35+01:00"},
    ]
    unknown = [
        {"question": "where", "kind": "report", "state": "UNKNOWN",
         "text": "UNKNOWN lo stato live di gateway, coda e Control Center: non misurato ora.",
         "source": "none", "observed_at": "UNKNOWN"},
    ]
    raw = demonstrated + reported + unknown
    separated = {name: [] for name in _LAYERS}
    for fact in raw:
        if fact["state"] == "DEMONSTRATED":
            separated["demonstrated"].append(fact)
        elif fact["state"] == "UNKNOWN":
            separated["unknown"].append(fact)
        elif fact["kind"] == "proposal":
            separated["proposal"].append(fact)
        elif fact["observed_at"].startswith("2026-11-13") or fact["observed_at"].startswith("2026-11-12"):
            separated["historical"].append(fact)
            separated["reported"].append(fact)
        else:
            separated["reported"].append(fact)
    folded = answer_questions(raw, authorized=True)
    return {"layers": separated, "module": folded, "live_update": False,
            "personal_memory": False, "contradictions": contradictions(index)}
