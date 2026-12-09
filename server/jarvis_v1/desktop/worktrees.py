"""Read-only git worktree list. It does not open project documents."""
from __future__ import annotations

import subprocess
from pathlib import Path


def list_worktrees(repo: Path) -> dict:
    try:
        completed = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=str(repo), capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"state": "UNKNOWN", "items": [], "live": False}
    if completed.returncode != 0:
        return {"state": "UNKNOWN", "items": [], "live": False}
    items: list[dict] = []
    current: dict = {}
    for line in completed.stdout.splitlines():
        if line.startswith("worktree "):
            if current:
                items.append(current)
            current = {"path": line.split(" ", 1)[1]}
        elif line.startswith("HEAD ") and current:
            current["head"] = line.split(" ", 1)[1]
        elif line.startswith("branch ") and current:
            current["branch"] = line.split(" ", 1)[1]
        elif line == "detached" and current:
            current["branch"] = "DETACHED"
    if current:
        items.append(current)
    return {"state": "LISTED" if items else "UNKNOWN", "items": items, "live": False}


def format_worktrees(repo: Path) -> str:
    listed = list_worktrees(repo)
    if listed["state"] != "LISTED":
        return "Worktree: UNKNOWN. Nessun elenco letto."
    lines = ["Worktree git, sola lettura. Non è lo stato live delle missioni."]
    for item in listed["items"]:
        head = str(item.get("head") or "UNKNOWN")[:12]
        lines.append(f"- {item.get('branch') or 'UNKNOWN'} {head} {item.get('path')}")
    return "\n".join(lines)
