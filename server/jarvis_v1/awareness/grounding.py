"""Give the local model one authorized skill packet and nothing else."""
from __future__ import annotations

import json
import re

from .grant import ReadGrant, SessionStore
from .sandbox import PathRejected
from .skills import get_mission_report, get_nexus_status, list_active_missions

_ID = re.compile(r"\b((?:TASK_[A-Za-z0-9_]{1,64})|(?:JV|CC)-[0-9]{2})\b")
_UNSAFE = re.compile(r"\.\.|[\\]|https?://|[A-Za-z]:/")


def select_skill(question: str):
    if _UNSAFE.search(question or ""):
        raise PathRejected("PATH_REJECTED")
    text = (question or "").strip().lower()
    if not text:
        return None, None
    if re.search(r"\b(missioni|missione|bloccate|bloccata|bloccato)\b", text):
        return "list_active_missions", None
    if re.search(r"\b(rapporto|report|control center)\b", text):
        match = _ID.search(question)
        if re.search(r"\bultimo\b", text) and "control center" in text:
            return "get_mission_report", "LATEST_CC"
        return "get_mission_report", match.group(1) if match else None
    if re.search(r"\b(nexus|codex|prossimi|punto)\b", text):
        return "get_nexus_status", None
    return None, None


def run_skill(grant: ReadGrant, root, skill: str, mission_id, **kwargs):
    if skill == "get_nexus_status":
        return get_nexus_status(grant, root, **kwargs)
    if skill == "list_active_missions":
        return list_active_missions(grant, root, **kwargs)
    if skill == "get_mission_report":
        return get_mission_report(grant, root, mission_id, **kwargs)
    raise PermissionError("SKILL_REJECTED")


def _compact_fact(fact: dict) -> dict:
    kept = {}
    for key in ("subject", "task_id", "title", "state", "source", "observed_at",
                "verification", "reason", "ref", "reachable", "ollama_reachable"):
        if key in fact and fact[key] is not None:
            kept[key] = fact[key]
    if fact.get("steps"):
        kept["steps"] = list(fact["steps"])[:3]
    if fact.get("names"):
        kept["worktree_count"] = len(fact["names"])
    if fact.get("tasks"):
        kept["tasks"] = [_compact_fact(item) for item in fact["tasks"][:5]]
    return kept


def grounding_prompt(question: str, packet: dict) -> str:
    compact = {
        "skill": packet.get("skill"),
        "state": packet.get("state"),
        "source": packet.get("source"),
        "observed_at": packet.get("observed_at"),
        "limits": packet.get("limits") or [],
        "facts": [_compact_fact(item) for item in (packet.get("facts") or []) if isinstance(item, dict)],
    }
    body = json.dumps(compact, ensure_ascii=True, sort_keys=True)
    return (
        "Rispondi in italiano, in al massimo sei frasi, usando soltanto il JSON. "
        "Indica fonte, timestamp e stato. Se un dato manca, dillo. "
        "Non calcolare percentuali e non inventare missioni.\n"
        f"JSON:\n{body}\n"
        f"DOMANDA:\n{question.strip()}\n"
    )


def unsupported_claims(reply: str, packet: dict) -> dict:
    known = set()
    for fact in packet.get("facts") or []:
        if isinstance(fact, dict) and fact.get("task_id"):
            known.add(fact["task_id"])
        for task in fact.get("tasks") or []:
            if isinstance(task, dict) and task.get("task_id"):
                known.add(task["task_id"])
    invented = [item for item in set(re.findall(r"TASK_[A-Za-z0-9_]+", reply or ""))
                if item not in known]
    percents = re.findall(r"\d+\s*%", reply or "")
    allowed = " ".join(json.dumps(fact, ensure_ascii=True) for fact in packet.get("facts") or [])
    uncited = [item for item in percents if item.replace(" ", "") not in allowed.replace(" ", "")]
    return {"unknown_task_ids": invented, "uncited_percentages": uncited}


def answer(question: str, grant: ReadGrant, root, *, ask, sessions: SessionStore | None = None,
           **kwargs) -> dict:
    try:
        skill, mission_id = select_skill(question)
    except PathRejected as exc:
        return {"ok": False, "state": "DENIED", "error": str(exc), "reply": None, "packet": None}
    if skill is None:
        return {"ok": False, "state": "AMBIGUOUS", "error": "NO_AUTHORIZED_SKILL",
                "reply": "Nessuna skill autorizzata copre questa domanda.", "packet": None}
    try:
        packet = run_skill(grant, root, skill, mission_id, **kwargs)
    except PermissionError as exc:
        return {"ok": False, "state": "DENIED", "error": str(exc), "reply": None, "packet": None}
    except PathRejected as exc:
        return {"ok": False, "state": "DENIED", "error": str(exc), "reply": None, "packet": None}
    if sessions is not None:
        sessions.put(grant, packet)
    if packet["state"] in {"UNAVAILABLE", "REPORT_ABSENT", "AMBIGUOUS"}:
        reply = (
            f"Stato {packet['state']}. Fonte {packet['source']}. "
            f"Osservato {packet['observed_at']}. Limiti: {', '.join(packet['limits']) or 'nessuno'}."
        )
        return {"ok": packet["ok"], "state": packet["state"], "error": None,
                "reply": reply, "packet": packet, "model_used": False}
    prompt = grounding_prompt(question, packet)
    result = ask(prompt) if ask else {"ok": False, "error": "MODEL_NOT_CALLED"}
    reply_text = result.get("reply") if isinstance(result, dict) else result
    failed = isinstance(result, dict) and result.get("ok") is False
    if failed or not str(reply_text or "").strip():
        fallback = (
            f"Stato {packet['state']}. Fonte {packet['source']}. "
            f"Osservato {packet['observed_at']}. Limiti: {', '.join(packet['limits']) or 'nessuno'}."
        )
        return {"ok": True, "state": packet["state"], "error": None, "reply": fallback,
                "packet": packet, "model_used": True, "model_grounded": False,
                "model_error": (result or {}).get("gateway_error") or (result or {}).get("error")}
    raw = result.get("reply")
    claims = unsupported_claims(raw or "", packet)
    accepted = not claims["unknown_task_ids"] and not claims["uncited_percentages"]
    if not accepted:
        raw = (
            f"Il modello ha aggiunto dati assenti dal pacchetto. "
            f"Stato {packet['state']}. Fonte {packet['source']}. "
            f"Osservato {packet['observed_at']}."
        )
    return {"ok": True, "state": packet["state"], "error": None, "reply": raw, "packet": packet,
            "model_used": True, "model_grounded": accepted, "claims": claims}
