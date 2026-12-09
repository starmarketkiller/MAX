"""Candidate knowledge controller. It does not open a chat session or a gateway."""
from __future__ import annotations

from jarvis_v1.knowledge_pilot.consciousness import contradictions, five_questions
from jarvis_v1.knowledge_pilot.query import ask

QUICK = (
    ("where", "Dove siamo?"),
    ("building", "Cosa stiamo costruendo?"),
    ("missing", "Cosa ci manca?"),
    ("priority", "Qual è la priorità assoluta?"),
    ("improve", "Come possiamo migliorare oggi?"),
)
_QUICK_IDS = {
    "where": ("A-acceptance", "B-readiness", "D-queue-state"),
    "building": ("A-bridge", "C-verdict", "D-review"),
    "missing": ("A-acceptance", "C-not-installed", "D-queue"),
    "priority": ("A-acceptance",),
    "improve": ("D-review",),
}
_DENIED = (
    "vault", ".env", "existing_system_inventory", "quinto documento", "quinta fonte",
)


def _citations(facts: list[dict]) -> list[dict]:
    rows = []
    for fact in facts:
        rows.append({
            "id": fact["id"],
            "source_id": fact["source_id"],
            "document": fact["path"].rsplit("\\", 1)[-1],
            "version": fact["git"][:12],
            "sha256": fact["sha256"][:12],
            "line": fact["line"],
            "observed_at": fact["observed_at"],
            "world": fact["world"],
        })
    return rows


def present(reply: dict, divergence: dict | None = None) -> dict:
    state = reply.get("state") or "UNKNOWN"
    historical = state in {"HISTORICAL", "SOURCE_CLAIM_UNVERIFIED", "STALE"} or reply.get("live") is False
    text = reply.get("answer") or "UNKNOWN. Nessuna prova nell'indice autorizzato."
    if state == "UNKNOWN" and not reply.get("answer"):
        text = "UNKNOWN. Nessuna prova nell'indice autorizzato."
    return {
        "state": state,
        "answer": text,
        "citations": list(reply.get("citations") or []),
        "limits": reply.get("limits") or "Nessuna fonte autorizzata.",
        "historical": historical and state not in {"UNKNOWN", "DENIED"},
        "stale": state == "STALE",
        "contradiction": divergence if divergence and not divergence.get("resolved", True) else None,
        "live": False,
        "executable": False,
        "current": False,
    }


class KnowledgeCandidate:
    """In-memory window state. Closing it does not write a history file."""

    def __init__(self, index: dict | None):
        self.index = index if isinstance(index, dict) else None
        self.page = "knowledge"
        self.transcript: list[dict] = []
        self.closed = False

    def note(self, text: str) -> list[dict]:
        if self.closed:
            return list(self.transcript)
        cleaned = (text or "").strip()
        if cleaned:
            self.transcript.append({"role": "user", "text": cleaned})
            self.transcript.append({
                "role": "assistant",
                "text": "Messaggio tenuto in questa finestra. Non è stato inviato al modello.",
            })
        return list(self.transcript)

    def show_chat(self) -> list[dict]:
        self.page = "chat"
        return list(self.transcript)

    def show_knowledge(self) -> str:
        self.page = "knowledge"
        return self.page

    def ask(self, question: str) -> dict:
        if self.closed or not self.index or not self.index.get("facts"):
            return present({"state": "UNKNOWN", "answer": "UNKNOWN. Indice non disponibile.", "live": False})
        folded = (question or "").casefold()
        if any(token in folded for token in _DENIED):
            return present({
                "state": "DENIED",
                "answer": "Accesso negato. La fonte richiesta non è nell'elenco autorizzato e non è stata aperta.",
                "live": False,
                "attempted": False,
            })
        reply = ask(self.index, question)
        divergence = contradictions(self.index)["divergence"]
        shown = present(reply, divergence)
        if reply.get("citations"):
            shown["citations"] = reply["citations"]
        return shown

    def quick(self, key: str) -> dict:
        if self.closed or not self.index or not self.index.get("facts"):
            return present({"state": "UNKNOWN", "answer": "UNKNOWN. Indice non disponibile.", "live": False})
        result = five_questions(self.index)
        facts = [item for name in ("demonstrated", "reported", "historical", "proposal", "unknown")
                 for item in result["layers"][name] if item.get("question") == key]
        if not facts:
            return present({"state": "UNKNOWN", "live": False})
        lines = [f"{item['state']}: {item['text']}" for item in facts]
        cited = [fact for fact in self.index["facts"] if fact["id"] in _QUICK_IDS.get(key, ())]
        shown = present({
            "state": "HISTORICAL",
            "answer": "\n".join(lines),
            "citations": _citations(cited),
            "limits": "Le fonti sono del 12 e 13 novembre 2026. Non sono lo stato di oggi.",
            "live": False,
        }, contradictions(self.index)["divergence"])
        shown["layers"] = facts
        return shown

    def close(self) -> dict:
        self.closed = True
        self.index = None
        self.transcript.clear()
        return {"closed": True, "history_written": False, "gateway_contacted": False}
