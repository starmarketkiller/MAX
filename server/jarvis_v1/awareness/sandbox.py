"""Allowlisted reads. A path outside the list never opens."""
from __future__ import annotations

from pathlib import Path

_REPORT_ROOTS = (
    "NEXUS_JV06_LOCAL_CHAT",
    "NEXUS_JV07_LOCAL_CHAT",
    "NEXUS_CC00_DISCOVERY",
    "NEXUS_CC01_INTEGRATION",
)
_QUEUE_REL = "server/orchestrator_v1/runtime_state/task_queue_v1.json"
_LEDGER_REL = "server/orchestrator_v1/runtime_state/event_ledger_v1.jsonl"
_REGISTRY_REL = "server/orchestrator_v1/runtime_state/report_attestation_v1.json"
_SECRET_NAMES = {".env", ".env.local", "credentials.json", "id_rsa"}


class PathRejected(PermissionError):
    pass


def _relative(root: Path, candidate: Path) -> str:
    return candidate.resolve().relative_to(root.resolve()).as_posix()


def resolve_allowed(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "\\")):
        raise PathRejected("PATH_REJECTED")
    if ".." in Path(relative).parts or ":" in relative:
        raise PathRejected("PATH_REJECTED")
    candidate = (root / relative).resolve()
    try:
        rel = _relative(root, candidate)
    except ValueError as exc:
        raise PathRejected("PATH_REJECTED") from exc
    if any(part in _SECRET_NAMES or part.startswith(".env") for part in Path(rel).parts):
        raise PathRejected("PATH_REJECTED")
    allowed = rel in {_QUEUE_REL, _LEDGER_REL, _REGISTRY_REL, ".git/HEAD"}
    allowed = allowed or (rel.startswith(".git/worktrees/") and rel.endswith(("/HEAD", "/gitdir")))
    allowed = allowed or any(rel == root_name or rel.startswith(root_name + "/") for root_name in _REPORT_ROOTS)
    if not allowed:
        raise PathRejected("PATH_REJECTED")
    if rel.startswith(".git/"):
        return candidate
    if candidate.suffix.lower() not in {".md", ".json", ".jsonl", ".sha256", ""} and candidate.name != "HEAD":
        raise PathRejected("PATH_REJECTED")
    return candidate
