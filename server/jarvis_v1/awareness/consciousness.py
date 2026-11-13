"""Five project questions. Answers come only from authorized facts."""
from __future__ import annotations

QUESTIONS = ("where", "building", "missing", "priority", "improve")
_KINDS = {"report": "reported", "proposal": "proposal", "attested": "attested"}


def answer_questions(facts: list[dict] | None, *, authorized: bool) -> dict:
    if not authorized:
        return {"ok": False, "state": "UNKNOWN", "live_update": False,
                "answers": {name: _unknown() for name in QUESTIONS}}
    grouped: dict[str, list[dict]] = {name: [] for name in QUESTIONS}
    for fact in facts or []:
        if not isinstance(fact, dict):
            continue
        question = fact.get("question")
        if question not in grouped:
            continue
        kind = fact.get("kind") if fact.get("kind") in _KINDS else None
        grouped[question].append({
            "text": fact.get("text") or "UNKNOWN",
            "source": fact.get("source") or "UNKNOWN",
            "observed_at": fact.get("observed_at") or "UNKNOWN",
            "verification": _KINDS.get(kind, "UNKNOWN"),
            "state": fact.get("state") or "UNKNOWN",
        })
    answers = {}
    for name, items in grouped.items():
        if not items:
            answers[name] = _unknown()
            continue
        states = {item["state"] for item in items}
        status = "CONTRADICTORY" if len(states) > 1 else items[0]["state"]
        answers[name] = {"state": status, "facts": items, "live_update": False}
    return {"ok": True, "state": "AVAILABLE", "live_update": False, "answers": answers}


def _unknown() -> dict:
    return {"state": "UNKNOWN", "facts": [], "live_update": False,
            "text": "UNKNOWN. Nessuna fonte autorizzata."}
