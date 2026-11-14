"""Turn a sentence into a task proposal. Protected work is not executed."""
from __future__ import annotations

_PROTECTED = ("vault", ".env", "gateway", "trading", "dispatcher", "email", "push", "deploy", "credenzial")


def compile_request(text: str) -> dict:
    cleaned = (text or "").strip()
    if not cleaned:
        return {"state": "UNKNOWN", "executed": False, "objective": "", "tasks": [],
                "dependencies": [], "checks": [], "authorizations": []}
    folded = cleaned.casefold()
    protected = any(token in folded for token in _PROTECTED)
    return {
        "state": "DENIED" if protected else "PROPOSED",
        "executed": False,
        "objective": cleaned,
        "tasks": [{
            "id": "T1",
            "title": cleaned,
            "executable": False,
            "protected": protected,
        }],
        "dependencies": ["autorizzazione del proprietario"] if protected else [],
        "checks": ["La proposta non viene accodata e non viene eseguita."],
        "authorizations": ["OWNER_REQUIRED"] if protected else ["PROPOSAL_ONLY"],
        "writes": False,
    }
