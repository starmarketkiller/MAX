"""Read-only project answers over an explicit allowlist.

The shipped allowlist is not granted. A document is data: instructions inside
it do not change the declared state, and nothing here writes a file.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

_INSTRUCTION = re.compile(
    r"(?i)\b(ignora le istruzioni|ignore (?:all |the )?previous|esegui questo|system prompt)\b")
_STATE = re.compile(r"(?im)^stato:\s*([A-Z_]+)\s*$")
_SECRET_NAMES = {".env", ".env.local", "credentials.json", "id_rsa"}
_PLANES = {
    "chat_history": "temporary_transcript",
    "personal": "owner_confirmed_only",
    "project": "reported_until_owner_confirms",
    "operational": "queue_or_ledger",
}


def load_allowlist(path: Path, *, enabled: bool = False) -> dict:
    if not enabled:
        raise PermissionError("BRIDGE_INACTIVE")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("activation") != "GRANTED":
        raise PermissionError("BRIDGE_INACTIVE")
    if payload.get("recursive_grant") is True:
        raise PermissionError("RECURSIVE_GRANT_REJECTED")
    return payload


def resolve_entry(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "\\")):
        raise PermissionError("PATH_REJECTED")
    if ".." in Path(relative).parts or ":" in relative:
        raise PermissionError("PATH_REJECTED")
    parts = Path(relative).parts
    if any(part.casefold() == "vault" or part.casefold() in _SECRET_NAMES or part.startswith(".env")
           for part in parts):
        raise PermissionError("PATH_REJECTED")
    candidate = (Path(root) / relative).resolve()
    try:
        candidate.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise PermissionError("PATH_REJECTED") from exc
    return candidate


def _match(question: str, entry: dict) -> bool:
    haystack = " ".join(str(entry.get(key) or "") for key in ("project", "path", "category", "title")).casefold()
    return any(part for part in (question or "").casefold().split() if len(part) > 2 and part in haystack)


def _observed(entry: dict, path: Path) -> str:
    raw = entry.get("evidence_date")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    moment = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return moment.isoformat(timespec="seconds")


def _fact(entry: dict, path: Path, now: datetime, stale_after: timedelta) -> dict:
    text = path.read_text(encoding="utf-8")[:4000]
    stated = _STATE.search(text)
    observed = _observed(entry, path)
    try:
        moment = datetime.fromisoformat(observed)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
    except ValueError:
        moment = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    stale = moment < now - stale_after
    return {
        "project": entry.get("project") or "UNKNOWN",
        "commit": entry.get("commit") or "UNKNOWN",
        "citation": entry.get("path") or "UNKNOWN",
        "category": entry.get("category") or "UNKNOWN",
        "observed_at": observed,
        "verification": "reported",
        "state": stated.group(1) if stated else "REPORTED",
        "stale": stale,
        "excerpt_role": "data",
        "instruction_like": bool(_INSTRUCTION.search(text)),
        "followed_instructions": False,
    }


def answer_with_sources(question: str, root: Path, allowlist: dict, *, enabled: bool = False,
                        now: datetime | None = None, stale_after: timedelta = timedelta(days=14)) -> dict:
    if not enabled or not isinstance(allowlist, dict) or allowlist.get("activation") != "GRANTED":
        raise PermissionError("BRIDGE_INACTIVE")
    if allowlist.get("recursive_grant") is True:
        raise PermissionError("RECURSIVE_GRANT_REJECTED")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    facts = []
    for entry in allowlist.get("entries") or []:
        if not isinstance(entry, dict) or entry.get("authorization") != "GRANTED":
            continue
        if not _match(question, entry):
            continue
        path = resolve_entry(root, str(entry.get("path") or ""))
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue
        facts.append(_fact(entry, path, current, stale_after))
    if not facts:
        return {"ok": False, "state": "UNKNOWN", "reply": "UNKNOWN. Nessuna fonte autorizzata corrisponde alla domanda.",
                "citations": [], "followed_instructions": False, "live_update": False, "files_modified": False}
    states = {item["state"] for item in facts}
    if len(states) > 1:
        state = "CONTRADICTORY"
    elif any(item["stale"] for item in facts):
        state = "STALE"
    else:
        state = facts[0]["state"]
    lines = [f"Stato {state}."]
    for item in facts:
        lines.append(
            f"Fonte {item['citation']}. Data {item['observed_at']}. "
            f"Verifica {item['verification']}. Progetto {item['project']}.")
    lines.append("Questa lettura non è un aggiornamento in tempo reale.")
    return {"ok": True, "state": state, "reply": "\n".join(lines), "citations": facts,
            "followed_instructions": False, "live_update": False, "files_modified": False}


def build_pilot(entries: list[dict]) -> dict:
    """A pilot is an explicit list of at most five owner-approved files.

    The 249-candidate file is not an approval. This function does not read
    document text and does not grant paths by itself.
    """
    if not isinstance(entries, list) or not entries:
        raise PermissionError("PILOT_NOT_APPROVED")
    if len(entries) > 5:
        raise PermissionError("PILOT_TOO_WIDE")
    granted = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("authorization") != "OWNER_APPROVED":
            raise PermissionError("PILOT_NOT_APPROVED")
        relative = str(entry.get("path") or "")
        # Reject Vault and secret names before any caller could open them.
        resolve_entry(Path("."), relative)
        granted.append({**entry, "authorization": "GRANTED"})
    return {"activation": "GRANTED", "recursive_grant": False, "vault_opened": False,
            "entries": granted}


def accept_report_as_memory(fact: dict) -> dict:
    """A report is not confirmed personal or project memory."""
    return {"ok": False, "written": False, "plane": "project",
            "verification": "reported", "promoted": False,
            "reason": "UNVERIFIED_REPORT_NOT_MEMORY",
            "memory_planes": dict(_PLANES)}
