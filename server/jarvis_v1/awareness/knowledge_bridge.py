"""Read-only project lookup over a caller-supplied catalog.

The catalog is not a second source of truth. Real repositories, the Vault,
and secret files stay closed unless a later authorization turns the bridge on
and points it at an already authorized document. Instructions inside a
document are data. They do not change the declared state.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_INSTRUCTION = re.compile(
    r"(?i)\b(ignora le istruzioni|ignore (?:all |the )?previous|esegui questo|system prompt)\b")
_SECRET_NAMES = {".env", ".env.local", "credentials.json", "id_rsa"}
_KINDS = {"report": "reported", "proposal": "proposal", "attested": "attested"}


def load_index(path: Path, *, enabled: bool = False) -> list[dict]:
    if not enabled:
        raise PermissionError("BRIDGE_INACTIVE")
    candidate = Path(path)
    parts = {part.casefold() for part in candidate.parts}
    if "vault" in parts or candidate.name.casefold() in _SECRET_NAMES or candidate.name.startswith(".env"):
        raise PermissionError("PATH_REJECTED")
    payload = json.loads(candidate.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("INDEX_UNREADABLE")
    return [item for item in payload if isinstance(item, dict)]


def _allowed(record: dict) -> bool:
    raw = str(record.get("path") or "")
    parts = {part.casefold() for part in Path(raw).parts}
    if "vault" in parts or Path(raw).name.casefold() in _SECRET_NAMES:
        return False
    return True


def _view(record: dict) -> dict:
    kind = record.get("kind") if record.get("kind") in _KINDS else None
    body = str(record.get("body") or "")
    return {
        "project": record.get("project") or "UNKNOWN",
        "commit": record.get("commit") or "UNKNOWN",
        "observed_at": record.get("updated_at") or "UNKNOWN",
        "citation": record.get("path") or "UNKNOWN",
        "kind": kind or "UNKNOWN",
        "verification": _KINDS.get(kind, "UNKNOWN"),
        "state": record.get("state") or "UNKNOWN",
        "title": record.get("title") or "UNKNOWN",
        "excerpt_role": "data",
        "instruction_like": bool(_INSTRUCTION.search(body)),
        "followed_instructions": False,
        "excerpt": body[:240],
    }


def search_catalog(question: str, catalog: list[dict]) -> dict:
    text = (question or "").casefold()
    hits = []
    for record in catalog:
        if not isinstance(record, dict) or not _allowed(record):
            continue
        haystack = " ".join(str(record.get(key) or "") for key in ("project", "title", "path", "id")).casefold()
        if text and any(part for part in text.split() if len(part) > 2 and part in haystack):
            hits.append(_view(record))
    if not hits:
        return {"ok": False, "state": "UNKNOWN", "error": "NO_MATCH", "citations": [],
                "followed_instructions": False, "bridge_active_on_real_sources": False}
    return {"ok": True, "state": hits[0]["state"], "error": None, "citations": hits,
            "followed_instructions": False, "bridge_active_on_real_sources": False}
