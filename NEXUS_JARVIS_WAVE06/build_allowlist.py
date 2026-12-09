"""Build the ungranted document allowlist from filenames and timestamps.

It does not open the Vault, does not read document text, and does not grant access.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

ROOTS = (
    Path(r"C:\Users\User\ClaudeWork\MAX"),
    Path(r"C:\Users\User\ClaudeWork\MAX-wave01"),
)
PREFIXES = ("NEXUS_JV", "NEXUS_JARVIS", "NEXUS_CC", "NEXUS_AGENT_RADAR")
SECRET_PARTS = {".env", ".env.local", "credentials.json", "id_rsa", "vault"}
OUT = Path(r"C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_JARVIS_WAVE06\SOURCE_ALLOWLIST.json")


def category(relative: str) -> str:
    name = Path(relative).name.upper()
    top = relative.split("/", 1)[0]
    if "REVIEW" in name:
        return "independent_review"
    if "CHECKLIST" in name:
        return "activity_register"
    if any(part in name for part in ("APPROVAL", "RISK", "BLOCK", "GATE", "DECISION")):
        return "decision_or_block"
    if top.startswith("NEXUS_CC"):
        return "control_center"
    if "RADAR" in top:
        return "agent_radar"
    if "RESEARCH" in name or "RESEARCH" in top:
        return "research_report"
    return "jarvis_progress"


def directory_commit(root: Path, directory: str) -> str:
    try:
        value = subprocess.check_output(
            ["git", "-C", str(root), "log", "-1", "--format=%h", "--", directory],
            text=True, stderr=subprocess.DEVNULL).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "UNKNOWN"
    return value or "UNKNOWN"


def collect(root: Path) -> list[dict]:
    commits = {}
    rows = []
    for child in root.iterdir():
        if not child.is_dir() or not child.name.startswith(PREFIXES):
            continue
        for path in child.rglob("*.md"):
            parts = {part.casefold() for part in path.parts}
            if parts & SECRET_PARTS or ".git" in parts or "VAULT" in path.name.upper():
                continue
            relative = path.relative_to(root).as_posix()
            top = relative.split("/", 1)[0]
            if top not in commits:
                commits[top] = directory_commit(root, top)
            moment = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
            rows.append({
                "path": relative,
                "root": str(root),
                "project": top,
                "category": category(relative),
                "sensitivity": "PROJECT_DOCUMENT",
                "commit": commits[top],
                "evidence_date": moment.isoformat(timespec="seconds"),
                "provenance": "filename-and-mtime",
                "authorization": "REQUIRED_NOT_GRANTED",
            })
    return rows


def main() -> None:
    entries = []
    for root in ROOTS:
        entries.extend(collect(root))
    entries.sort(key=lambda item: (item["root"], item["path"]))
    payload = {
        "activation": "NOT_GRANTED",
        "recursive_grant": False,
        "vault_opened": False,
        "excluded": ["vault", ".env", ".claude/worktrees", "MT5 paths", "home directory"],
        "entries": entries,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"entries={len(entries)} activation={payload['activation']}")


if __name__ == "__main__":
    main()
