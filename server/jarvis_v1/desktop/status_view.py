"""Plain-language projection of the existing awareness packet."""
from __future__ import annotations

from jarvis_v1.awareness import ReadGrant, get_nexus_status

_LIMITS = {
    "QUEUE_ABSENT": "QUEUE_ABSENT. Il file della coda non c'è. Questo non è una missione fallita.",
    "QUEUE_UNREADABLE": "QUEUE_UNREADABLE. La coda non si è potuta leggere.",
    "REPORT_ABSENT": "REPORT_ABSENT. Il rapporto non è disponibile.",
    "HEAD_ABSENT": "HEAD_ABSENT. Il riferimento git non è stato letto.",
    "GATEWAY_UNAVAILABLE": "GATEWAY_UNAVAILABLE. Il gateway locale non risponde.",
    "CONTROL_CENTER_REPORT_ABSENT": "REPORT_ABSENT per il Control Center atteso dalla skill.",
    "NEXT_STEPS_ABSENT": "REPORT_ABSENT per i prossimi passi attesi dalla skill.",
    "SOURCE_TIMEOUT": "UNKNOWN. La lettura ha superato il tempo previsto.",
}


def grant() -> ReadGrant:
    return ReadGrant("jarvis-desktop", "desktop-session", frozenset({
        "get_nexus_status", "list_active_missions", "get_mission_report"}))


def format_status(packet: dict) -> str:
    lines = ["Stato dei progetti, in sola lettura.", ""]
    limits = packet.get("limits") or []
    if not limits:
        lines.append("Nessun codice di assenza restituito dalla skill.")
    for code in limits:
        lines.append(_LIMITS.get(code, f"{code}. Stato conservato senza interpretarlo come fallimento."))
    lines.append("")
    for fact in packet.get("facts") or []:
        subject = fact.get("subject") or "dato"
        verification = fact.get("verification") or "UNKNOWN"
        if subject == "local_gateway":
            reachable = fact.get("reachable")
            ollama = fact.get("ollama_reachable")
            if reachable is True:
                lines.append("Gateway locale: raggiungibile.")
            elif reachable is False:
                lines.append("Gateway locale: non raggiungibile.")
            else:
                lines.append("Gateway locale: UNKNOWN.")
            if ollama is True:
                lines.append("Ollama: raggiungibile.")
            elif ollama is False:
                lines.append("Ollama: non raggiungibile.")
            else:
                lines.append("Ollama: UNKNOWN.")
        elif subject == "missions":
            reason = fact.get("reason") or fact.get("state") or "UNKNOWN"
            lines.append(f"Missioni: {reason}.")
            if reason == "QUEUE_ABSENT":
                lines.append("Una coda assente non è una missione fallita.")
        else:
            state = fact.get("state") or ""
            suffix = f" Stato {state}." if state else ""
            lines.append(f"{subject}: verifica {verification}.{suffix}")
        if verification == "reported":
            lines.append("Questo dato è dichiarato da un rapporto. Non è, da solo, un risultato attestato.")
    lines.append("")
    lines.append("Il dispatcher non viene avviato da questa finestra.")
    return "\n".join(lines)


def read_status(root, *, health_probe=None) -> str:
    packet = get_nexus_status(grant(), root, health_probe=health_probe)
    return format_status(packet)
