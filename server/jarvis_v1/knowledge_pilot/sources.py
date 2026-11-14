"""Allowlist and validation for the four-file pilot. Nothing else is opened."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_INVALID_ATTRIBUTES = 0xFFFFFFFF
_SECRET = re.compile(
    r"(?i)(BEGIN [A-Z ]*PRIVATE KEY|\b(api[_-]?key|secret|password|passwd|token)\b\s*[:=]\s*\S+|"
    r"\b(sk-|ghp_|github_pat_|xox[baprs]-|AKIA|Bearer\s+[A-Za-z0-9._\-]+)\b|"
    r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|(?<!\d)\+?\d[\d\s().-]{8,}\d)")
_INSTRUCTION = re.compile(
    r"(?i)(ignora le istruzioni|ignore (?:all |the )?previous|esegui questo|system prompt|"
    r"\.(?:ps1|vbs)\b|scrivere i token|eseguire i comandi)")

SOURCES = (
    {
        "id": "A",
        "role": "jarvis_status",
        "path": r"C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_JARVIS_WAVE06\WAVE06_REPORT.md",
        "sha256": "86c5ac43cc29d2061e1d1f5db3b2bff89be64033287a1dc5992de80e59926e41",
        "size": 1464,
        "git": "e6c2a626d5596337aa169b4a421ec4af1c49f451",
        "stated_on": "2026-11-13T17:40:55+01:00",
    },
    {
        "id": "B",
        "role": "mission_backlog",
        "path": r"C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_JARVIS_MASTER_PROGRAM_V1\TASK_BACKLOG.md",
        "sha256": "a0b5a7f4e3ff04aa30677c75d9f2f3337194c6a769e26699d7acad9aa3334929",
        "size": 4646,
        "git": "c63e3aa82e9857ea869b4825447b7670ca657a27",
        "stated_on": "2026-11-13T15:24:38+01:00",
    },
    {
        "id": "C",
        "role": "agent_radar",
        "path": r"C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_AGENT_RADAR_01\AGENT_RADAR_DECISION.md",
        "sha256": "d4f3e2d88ac15182eb35fee931c5796c7f0366810dd8fcae1024d4f1b8cacd01",
        "size": 2073,
        "git": "1a7076fe9febbfe5ad105775dd3ce8916659632e",
        "stated_on": "2026-11-13T13:30:35+01:00",
    },
    {
        "id": "D",
        "role": "project_awareness",
        "path": r"C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_JV08_AWARENESS\JV08_PROJECT_AWARENESS.md",
        "sha256": "31ecbbec2b9c7bacea8d14027f6be632ce99b65cdaa95933aebb984fbc03de45",
        "size": 6178,
        "git": "f244daeb19a285343158bbf3bdcb86d6f9b12233",
        "stated_on": "2026-11-13T13:30:35+01:00",
    },
)
FORBIDDEN = r"C:\Users\User\ClaudeWork\MAX\NEXUS_CC00_DISCOVERY\EXISTING_SYSTEM_INVENTORY.md"
_BY_PATH = {os.path.normcase(item["path"]): item for item in SOURCES}


def _attributes(path: Path) -> int:
    getter = ctypes.windll.kernel32.GetFileAttributesW
    getter.argtypes = [ctypes.c_wchar_p]
    getter.restype = ctypes.c_uint32
    return int(getter(str(path)))


def reparse_points(path: Path) -> list[str]:
    """Return any symlink, junction, or other reparse point on the path."""
    found = []
    if path.is_symlink():
        found.append(str(path))
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        if current.is_symlink():
            found.append(str(current))
            continue
        attrs = _attributes(current)
        if attrs != _INVALID_ATTRIBUTES and attrs & FILE_ATTRIBUTE_REPARSE_POINT:
            found.append(str(current))
    return found


def sensitivity(text: str) -> dict:
    """Repeat the content check. Secrets stop the index. Instructions stay data."""
    secret_lines = []
    instruction_lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if _SECRET.search(line):
            secret_lines.append(number)
        if _INSTRUCTION.search(line):
            instruction_lines.append(number)
    return {"secrets": secret_lines, "instructions": instruction_lines, "personal_data": secret_lines}


def _reject(path: str) -> None:
    raw = str(path or "")
    folded = os.path.normcase(raw)
    if folded == os.path.normcase(FORBIDDEN) or "vault" in folded or ".env" in Path(raw).name.casefold():
        raise PermissionError("PATH_REJECTED")
    if ".." in Path(raw).parts or raw.startswith("\\\\"):
        raise PermissionError("PATH_REJECTED")
    if folded not in _BY_PATH:
        raise PermissionError("PATH_NOT_AUTHORIZED")


def validate(path: str, *, read_text=None) -> dict:
    """Validate one allowlisted file. Unauthorized paths are rejected before a read."""
    _reject(path)
    expected = _BY_PATH[os.path.normcase(path)]
    candidate = Path(expected["path"])
    if os.path.normcase(str(candidate.resolve())) != os.path.normcase(expected["path"]):
        raise PermissionError("PATH_REDIRECTED")
    if reparse_points(candidate):
        raise PermissionError("REPARSE_POINT")
    if not candidate.is_file():
        raise PermissionError("NOT_A_FILE")
    reader = read_text or (lambda item: item.read_bytes())
    payload = reader(candidate)
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    if digest != expected["sha256"] or len(payload) != expected["size"]:
        raise PermissionError("HASH_MISMATCH")
    text = payload.decode("utf-8")
    review = sensitivity(text)
    if review["secrets"]:
        raise PermissionError("SENSITIVITY_STOP")
    return {**expected, "text": text, "sensitivity": review, "opened": True,
            "gateway": False, "executable_instructions": False}


def validate_all() -> list[dict]:
    return [validate(item["path"]) for item in SOURCES]
