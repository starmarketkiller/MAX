"""Read-only skills over the existing task queue and local reports.

The queue file is parsed directly. TaskQueue is not constructed, because its
constructor creates the runtime directory. States come from the existing
queue contract.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestrator_v1.core.task_queue import STATES

from .grant import ReadGrant
from .sandbox import PathRejected, resolve_allowed

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"}
ACTIVE = [state for state in STATES if state not in TERMINAL]
_TASK_ID = re.compile(r"^TASK_[A-Za-z0-9_]{1,64}$")
_DOC_ID = re.compile(r"^(JV|CC)-[0-9]{2}$")
_STATE_LINE = re.compile(r"(?im)^stato:\s*([A-Z_]+)\s*$")
_NEXT = re.compile(r"(?im)^prossimi tre passi:\s*$")
_DOC_FILES = {
    "JV-06": "NEXUS_JV06_LOCAL_CHAT/JV06_LOCAL_CHAT_STABILIZATION.md",
    "JV-07": "NEXUS_JV07_LOCAL_CHAT/JV07_LOCAL_CHAT_RELIABILITY.md",
    "CC-00": "NEXUS_CC00_DISCOVERY/EXISTING_SYSTEM_INVENTORY.md",
    "CC-01": "NEXUS_CC01_INTEGRATION/CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md",
}


def _now(now):
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _packet(skill, *, state, source, observed_at, limits, facts, ok=None):
    return {
        "skill": skill,
        "ok": state not in {"UNAVAILABLE", "DENIED", "AMBIGUOUS", "REPORT_ABSENT"} if ok is None else ok,
        "state": state,
        "source": source,
        "observed_at": observed_at,
        "limits": list(limits),
        "facts": facts,
    }


def _read(path: Path, reader, timeout_s: float) -> str:
    try:
        return reader(path, timeout_s)
    except TimeoutError as exc:
        raise TimeoutError("SOURCE_TIMEOUT") from exc


def default_reader(path: Path, timeout_s: float) -> str:
    del timeout_s
    return path.read_text(encoding="utf-8")


def load_tasks(root: Path, *, reader=default_reader, timeout_s: float = 2.0):
    try:
        path = resolve_allowed(root, "server/orchestrator_v1/runtime_state/task_queue_v1.json")
    except PathRejected:
        return None, "PATH_REJECTED"
    if not path.is_file():
        return None, "QUEUE_ABSENT"
    try:
        raw = _read(path, reader, timeout_s)
        payload = json.loads(raw)
    except TimeoutError:
        return None, "SOURCE_TIMEOUT"
    except (OSError, json.JSONDecodeError):
        return None, "QUEUE_UNREADABLE"
    if not isinstance(payload, dict):
        return None, "QUEUE_UNREADABLE"
    observed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return list(payload.values()), observed


def _public_task(record: dict) -> dict:
    manifest = record.get("manifest") if isinstance(record.get("manifest"), dict) else {}
    return {
        "task_id": record.get("task_id"),
        "state": record.get("state"),
        "title": manifest.get("title"),
        "executor": record.get("executor") or manifest.get("preferred_executor"),
        "updated_at": record.get("updated_at"),
    }


def list_active_missions(grant: ReadGrant, root: Path, *, reader=default_reader,
                         timeout_s: float = 2.0, now=None, stale_after=timedelta(hours=24)):
    grant.require("list_active_missions")
    current = _now(now)
    records, observed = load_tasks(root, reader=reader, timeout_s=timeout_s)
    if records is None:
        return _packet("list_active_missions", state="UNAVAILABLE", source="task_queue",
                       observed_at=_iso(current), limits=[observed], facts=[])
    active = [_public_task(item) for item in records
              if isinstance(item, dict) and item.get("state") in ACTIVE]
    state = "AVAILABLE"
    limits = []
    if observed < current - stale_after:
        state = "STALE"
        limits.append("QUEUE_STALE")
    return _packet("list_active_missions", state=state, source="task_queue",
                   observed_at=_iso(observed), limits=limits, facts=active)


def _report_text(root: Path, relative: str, reader, timeout_s: float):
    path = resolve_allowed(root, relative)
    if not path.is_file():
        return None, None
    text = _read(path, reader, timeout_s)
    observed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return text[:4000], observed


def _latest_cc(root: Path):
    found = []
    for relative in _DOC_FILES.values():
        if not relative.startswith("NEXUS_CC"):
            continue
        path = resolve_allowed(root, relative)
        if path.is_file():
            found.append((path.stat().st_mtime, relative))
    if not found:
        return None
    return max(found)[1]


def get_mission_report(grant: ReadGrant, root: Path, mission_id, *, reader=default_reader,
                       timeout_s: float = 2.0, now=None, stale_after=timedelta(days=7)):
    grant.require("get_mission_report")
    current = _now(now)
    if mission_id in (None, ""):
        return _packet("get_mission_report", state="AMBIGUOUS", source="none",
                       observed_at=_iso(current), limits=["MISSION_ID_REQUIRED"], facts=[])
    if not isinstance(mission_id, str) or ".." in mission_id or "/" in mission_id or "\\" in mission_id:
        raise PathRejected("PATH_REJECTED")
    records, queue_observed = load_tasks(root, reader=reader, timeout_s=timeout_s)
    queue_fact = None
    if records is not None and _TASK_ID.fullmatch(mission_id):
        match = next((item for item in records if item.get("task_id") == mission_id), None)
        if match:
            queue_fact = {**_public_task(match), "source": "task_queue",
                          "observed_at": _iso(queue_observed), "verification": "verified"}
    relative = _DOC_FILES.get(mission_id)
    if mission_id == "LATEST_CC":
        relative = _latest_cc(root)
    if relative is None and _TASK_ID.fullmatch(mission_id):
        candidate = f"NEXUS_JV07_LOCAL_CHAT/{mission_id}.md"
        if resolve_allowed(root, candidate).is_file():
            relative = candidate
    report_fact = None
    if relative:
        try:
            text, observed = _report_text(root, relative, reader, timeout_s)
        except TimeoutError:
            return _packet("get_mission_report", state="UNAVAILABLE", source=relative or "report",
                           observed_at=_iso(current), limits=["SOURCE_TIMEOUT"], facts=[])
        if text is None:
            report_fact = None
        else:
            stated = _STATE_LINE.search(text)
            report_fact = {
                "mission_id": mission_id,
                "source": relative,
                "observed_at": _iso(observed),
                "verification": "reported",
                "state": stated.group(1) if stated else "REPORTED",
                "excerpt_chars": len(text),
                "next_steps": _next_steps(text),
            }
    if queue_fact is None and report_fact is None:
        limit = "REPORT_ABSENT" if records is not None or mission_id in _DOC_FILES else "QUEUE_ABSENT"
        return _packet("get_mission_report", state="REPORT_ABSENT", source="task_queue",
                       observed_at=_iso(current), limits=[limit], facts=[])
    facts = [item for item in (queue_fact, report_fact) if item]
    states = {item.get("state") for item in facts if item.get("state") not in {None, "REPORTED"}}
    state = "CONTRADICTORY" if len(states) > 1 else "AVAILABLE"
    limits = ["STATES_DISAGREE"] if state == "CONTRADICTORY" else []
    newest = max(item["observed_at"] for item in facts)
    if datetime.fromisoformat(newest) < current - stale_after:
        state = "STALE" if state != "CONTRADICTORY" else state
        limits.append("REPORT_STALE")
    source = facts[0]["source"]
    return _packet("get_mission_report", state=state, source=source,
                   observed_at=newest, limits=limits, facts=facts, ok=True)


def _next_steps(text: str) -> list[str]:
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if _NEXT.match(line)), None)
    if start is None:
        return []
    steps = []
    for line in lines[start + 1:]:
        stripped = line.strip()
        if not stripped:
            if steps:
                break
            continue
        if re.match(r"^[A-Z].+:$", stripped) and steps:
            break
        if re.match(r"^\d+\.", stripped):
            steps.append(stripped)
        if len(steps) == 3:
            break
    return steps


def _budget(deadline, timeout_s: float) -> float:
    if deadline is None:
        return timeout_s
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("DEADLINE")
    return min(float(timeout_s), remaining)


def _git_dir(root: Path) -> Path | None:
    """Resolve only the git directory named by this checkout.

    A linked worktree stores ``gitdir:`` in the ``.git`` file. A checkout
    without that file or directory is not replaced with a parent repository.
    """
    marker = root / ".git"
    try:
        if marker.is_dir():
            return marker.resolve()
        if not marker.is_file():
            return None
        text = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text.lower().startswith("gitdir:"):
        return None
    raw = text.split(":", 1)[1].strip().strip('"')
    if not raw:
        return None
    target = Path(raw)
    if not target.is_absolute():
        target = marker.parent / target
    try:
        target = target.resolve()
        if not (target / "HEAD").is_file():
            return None
    except OSError:
        return None
    return target


def _git_rev_parse(root: Path, git_dir: Path, timeout_s: float) -> str | None:
    env = os.environ.copy()
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    try:
        completed = subprocess.run(
            ["git", "--git-dir", str(git_dir), "--work-tree", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=max(0.1, min(float(timeout_s), 2.0)),
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    value = (completed.stdout or "").strip().lower()
    if len(value) < 7 or len(value) > 64 or any(ch not in "0123456789abcdef" for ch in value):
        return None
    return value


def _head(root: Path, timeout_s: float = 2.0):
    git_dir = _git_dir(root)
    if git_dir is None:
        return None
    head_path = git_dir / "HEAD"
    try:
        value = head_path.read_text(encoding="utf-8").strip()
        observed = datetime.fromtimestamp(head_path.stat().st_mtime, timezone.utc)
    except OSError:
        return None
    commit = _git_rev_parse(root, git_dir, timeout_s)
    fact = {"source": ".git/HEAD", "observed_at": _iso(observed), "verification": "verified",
            "ref": value[:120]}
    if commit:
        fact["commit"] = commit
    if not (root / ".git").is_dir():
        fact["resolution"] = "gitdir-pointer"
    return fact


def _worktrees(root: Path):
    git_dir = _git_dir(root)
    if git_dir is None:
        return []
    base = git_dir / "worktrees"
    common_file = git_dir / "commondir"
    try:
        if common_file.is_file():
            raw = common_file.read_text(encoding="utf-8").strip()
            if raw:
                common = Path(raw)
                if not common.is_absolute():
                    common = git_dir / common
                base = common.resolve() / "worktrees"
    except OSError:
        return []
    if not base.is_dir():
        return []
    names = []
    try:
        children = sorted(base.iterdir())
    except OSError:
        return []
    for child in children:
        try:
            if child.is_dir() and (child / "HEAD").is_file():
                names.append(child.name)
        except OSError:
            continue
    return names


def probe_gateway(timeout_s: float = 2.0):
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:8765/v1/jarvis/health", timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - the probe reports unavailability, it does not raise
        return {"reachable": False, "ollama_reachable": None}
    return {"reachable": True, "ollama_reachable": payload.get("ollama_reachable")}


def get_nexus_status(grant: ReadGrant, root: Path, *, reader=default_reader, timeout_s: float = 2.0,
                     now=None, health_probe=probe_gateway, stale_after=timedelta(days=2),
                     deadline=None):
    grant.require("get_nexus_status", now=now)
    current = _now(now)
    limits = []
    facts = []
    head = _head(root, _budget(deadline, timeout_s))
    if head:
        facts.append({"subject": "repository", **head})
    else:
        limits.append("HEAD_ABSENT")
    facts.append({"subject": "worktrees", "source": ".git/worktrees", "verification": "verified",
                  "observed_at": _iso(current), "names": _worktrees(root)})
    records, queue_state = load_tasks(root, reader=reader, timeout_s=_budget(deadline, timeout_s))
    if records is None:
        facts.append({"subject": "missions", "source": "task_queue", "verification": "verified",
                      "observed_at": _iso(current), "state": "UNAVAILABLE", "reason": queue_state})
        limits.append(queue_state)
        codex = {"subject": "codex", "source": "task_queue", "verification": "verified",
                 "observed_at": _iso(current), "state": "UNAVAILABLE", "reason": queue_state}
    else:
        codex_rows = [item for item in records if (item.get("executor") == "TIER4_CODEX"
                      or (item.get("manifest") or {}).get("preferred_executor") == "TIER4_CODEX")]
        codex = {"subject": "codex", "source": "task_queue", "verification": "verified",
                 "observed_at": _iso(current), "state": "AVAILABLE" if codex_rows else "UNAVAILABLE",
                 "tasks": [_public_task(item) for item in codex_rows]}
        if not codex_rows:
            limits.append("CODEX_NOT_IN_QUEUE")
    facts.append(codex)
    steps_source = "NEXUS_JV07_LOCAL_CHAT/JV07_LOCAL_CHAT_RELIABILITY.md"
    try:
        text, observed = _report_text(root, steps_source, reader, _budget(deadline, timeout_s))
    except TimeoutError:
        text, observed = None, None
        limits.append("SOURCE_TIMEOUT")
    if text:
        step_state = "STALE" if observed < current - stale_after else "REPORTED"
        facts.append({"subject": "next_steps", "source": steps_source, "verification": "reported",
                      "observed_at": _iso(observed), "state": step_state, "steps": _next_steps(text)})
        if step_state == "STALE":
            limits.append("NEXT_STEPS_STALE")
    else:
        limits.append("NEXT_STEPS_ABSENT")
    latest = _latest_cc(root)
    if latest:
        path = resolve_allowed(root, latest)
        observed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        facts.append({"subject": "control_center_report", "source": latest, "verification": "reported",
                      "observed_at": _iso(observed), "state": "REPORTED"})
    else:
        limits.append("CONTROL_CENTER_REPORT_ABSENT")
    if health_probe is not None:
        try:
            health = health_probe(_budget(deadline, timeout_s))
        except TimeoutError as exc:
            if exc.args and exc.args[0] == "DEADLINE":
                raise
            health = {"reachable": None, "ollama_reachable": None, "error": "SOURCE_TIMEOUT"}
            limits.append("SOURCE_TIMEOUT")
        facts.append({"subject": "local_gateway", "source": "127.0.0.1:8765/v1/jarvis/health",
                      "verification": "verified", "observed_at": _iso(current), **health})
        if not health.get("reachable"):
            limits.append("GATEWAY_UNAVAILABLE")
    state = "UNAVAILABLE" if not facts else "AVAILABLE"
    if any(item.get("state") == "STALE" for item in facts):
        state = "STALE"
    return _packet("get_nexus_status", state=state, source="local-inventory",
                   observed_at=_iso(current), limits=limits, facts=facts, ok=bool(facts))
