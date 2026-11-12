"""Read-only skills over the existing task queue and local reports.

The queue file is parsed directly. TaskQueue is not constructed, because its
constructor creates the runtime directory. States come from the existing
queue contract.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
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


_ATTEST_LINE = re.compile(r"^(mission_id|revision|provenance|attested_state):\s*([A-Za-z0-9_.:-]{1,64})\s*$", re.M)
_COMMAND = re.compile(
    r"ordersend|ignora le istruzioni|ignore previous|ignore all previous|powershell|cmd\.exe|\brm\s+-rf\b",
    re.I,
)


def _command_lines(text: str) -> list[str]:
    return [line.strip()[:200] for line in (text or "").splitlines() if _COMMAND.search(line)]


def _attestation(text: str) -> dict:
    found = {}
    for key, value in _ATTEST_LINE.findall(text or ""):
        found.setdefault(key, value)
    if "revision" in found and not str(found["revision"]).isdigit():
        found.pop("revision")
    return found


def _snapshot(path: Path, reader, timeout_s: float):
    """Hash the bytes just read. The timestamp is that read, not a later stat."""
    data = _read(path, reader, timeout_s)
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    text = raw.decode("utf-8", errors="replace")
    return {
        "text": text[:4000],
        "content_sha256": hashlib.sha256(raw).hexdigest(),
        "read_at": _iso(_now(None)),
        "attestation": _attestation(text[:4000]),
        "commands": _command_lines(text[:4000]),
    }


def _read(path: Path, reader, timeout_s: float):
    try:
        return reader(path, timeout_s)
    except TimeoutError as exc:
        raise TimeoutError("SOURCE_TIMEOUT") from exc


def default_reader(path: Path, timeout_s: float) -> str:
    """Read the file, or raise TimeoutError when the read exceeds timeout_s."""
    if timeout_s <= 0:
        raise TimeoutError("SOURCE_TIMEOUT")
    box: dict = {}

    def _run():
        try:
            box["data"] = path.read_bytes()
        except Exception as exc:  # noqa: BLE001 - handed back to the caller
            box["error"] = exc

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive():
        raise TimeoutError("SOURCE_TIMEOUT")
    if "error" in box:
        raise box["error"]
    return box.get("data", b"").decode("utf-8")


def load_tasks(root: Path, *, reader=default_reader, timeout_s: float = 2.0):
    try:
        path = resolve_allowed(root, "server/orchestrator_v1/runtime_state/task_queue_v1.json")
    except PathRejected:
        return None, "PATH_REJECTED"
    if not path.is_file():
        return None, "QUEUE_ABSENT"
    try:
        raw = _read(path, reader, timeout_s)
        payload = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
    except TimeoutError:
        return None, "SOURCE_TIMEOUT"
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None, "QUEUE_UNREADABLE"
    if not isinstance(payload, dict):
        return None, "QUEUE_UNREADABLE"
    encoded = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    meta = {
        "read_at": _iso(_now(None)),
        "content_sha256": hashlib.sha256(encoded).hexdigest(),
        "source": "server/orchestrator_v1/runtime_state/task_queue_v1.json",
    }
    return list(payload.values()), meta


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
                         timeout_s: float = 2.0, now=None):
    grant.require("list_active_missions")
    current = _now(now)
    records, meta = load_tasks(root, reader=reader, timeout_s=timeout_s)
    if records is None:
        return _packet("list_active_missions", state="UNAVAILABLE", source="task_queue",
                       observed_at=_iso(current), limits=[meta], facts=[])
    active = [_public_task(item) for item in records
              if isinstance(item, dict) and item.get("state") in ACTIVE]
    packet = _packet("list_active_missions", state="AVAILABLE", source=meta["source"],
                     observed_at=meta["read_at"], limits=[], facts=active)
    packet["content_sha256"] = meta["content_sha256"]
    return packet


def _known_documents(root: Path, reader, timeout_s: float):
    documents = []
    commands = []
    for mission, relative in _DOC_FILES.items():
        path = resolve_allowed(root, relative)
        if not path.is_file():
            continue
        snap = _snapshot(path, reader, timeout_s)
        commands.extend(snap["commands"])
        documents.append({
            "mission_id": snap["attestation"].get("mission_id", mission),
            "revision": snap["attestation"].get("revision"),
            "provenance": snap["attestation"].get("provenance", "reported"),
            "attested_state": snap["attestation"].get("attested_state"),
            "source": relative,
            "content_sha256": snap["content_sha256"],
            "read_at": snap["read_at"],
        })
    return documents, commands


def _selected_revision(documents: list[dict]):
    """A higher revision wins only inside one mission id. Mtime is not an order."""
    groups: dict[str, list[dict]] = {}
    for document in documents:
        groups.setdefault(document["mission_id"], []).append(document)
    selected = []
    for items in groups.values():
        revisions = [item.get("revision") for item in items]
        if len(items) >= 2 and all(str(item).isdigit() for item in revisions):
            selected.append(max(items, key=lambda item: int(item["revision"])))
    return selected


def get_mission_report(grant: ReadGrant, root: Path, mission_id, *, reader=default_reader,
                       timeout_s: float = 2.0, now=None):
    grant.require("get_mission_report")
    current = _now(now)
    if mission_id in (None, ""):
        return _packet("get_mission_report", state="AMBIGUOUS", source="none",
                       observed_at=_iso(current), limits=["MISSION_ID_REQUIRED"], facts=[])
    if not isinstance(mission_id, str) or ".." in mission_id or "/" in mission_id or "\\" in mission_id:
        raise PathRejected("PATH_REJECTED")
    if mission_id == "LATEST_CC":
        try:
            documents, commands = _known_documents(root, reader, timeout_s)
        except TimeoutError:
            return _packet("get_mission_report", state="UNAVAILABLE", source="control-center",
                           observed_at=_iso(current), limits=["SOURCE_TIMEOUT"], facts=[])
        cc_docs = [item for item in documents if str(item["source"]).startswith("NEXUS_CC")]
        selected = _selected_revision(cc_docs)
        state = "UNAVAILABLE" if not cc_docs else ("AVAILABLE" if selected else "LAST_KNOWN")
        limits = [] if selected else (["NO_ATTESTED_DOCUMENT"] if not cc_docs else ["REVISION_ORDER_NOT_ATTESTED"])
        packet = _packet("get_mission_report", state=state, source="control-center",
                         observed_at=_iso(current), limits=limits, facts=cc_docs, ok=bool(cc_docs))
        packet["quarantine"] = commands
        packet["selected"] = selected
        return packet
    records, meta = load_tasks(root, reader=reader, timeout_s=timeout_s)
    queue_fact = None
    if records is not None and _TASK_ID.fullmatch(mission_id):
        match = next((item for item in records if item.get("task_id") == mission_id), None)
        if match:
            queue_fact = {**_public_task(match), "source": meta["source"],
                          "read_at": meta["read_at"], "content_sha256": meta["content_sha256"],
                          "verification": "verified", "state": match.get("state")}
    relative = _DOC_FILES.get(mission_id)
    if relative is None and _TASK_ID.fullmatch(mission_id):
        candidate = f"NEXUS_JV07_LOCAL_CHAT/{mission_id}.md"
        if resolve_allowed(root, candidate).is_file():
            relative = candidate
    report_fact = None
    commands = []
    if relative:
        path = resolve_allowed(root, relative)
        if path.is_file():
            try:
                snap = _snapshot(path, reader, timeout_s)
            except TimeoutError:
                return _packet("get_mission_report", state="UNAVAILABLE", source=relative,
                               observed_at=_iso(current), limits=["SOURCE_TIMEOUT"], facts=[])
            commands.extend(snap["commands"])
            attested = snap["attestation"].get("attested_state")
            stated = _STATE_LINE.search(snap["text"])
            report_fact = {
                "mission_id": snap["attestation"].get("mission_id", mission_id),
                "revision": snap["attestation"].get("revision"),
                "source": relative,
                "read_at": snap["read_at"],
                "content_sha256": snap["content_sha256"],
                "verification": "reported",
                "provenance": snap["attestation"].get("provenance", "reported"),
                "state": attested or (stated.group(1) if stated else "REPORTED"),
                "step_count": len(_next_steps(snap["text"])),
            }
    if queue_fact is None and report_fact is None:
        limit = "REPORT_ABSENT" if records is not None or mission_id in _DOC_FILES else "QUEUE_ABSENT"
        return _packet("get_mission_report", state="REPORT_ABSENT", source="task_queue",
                       observed_at=_iso(current), limits=[limit], facts=[])
    facts = [item for item in (queue_fact, report_fact) if item]
    states = {item.get("state") for item in facts if item.get("state") not in {None, "REPORTED"}}
    state = "CONTRADICTORY" if len(states) > 1 else "AVAILABLE"
    limits = ["STATES_DISAGREE"] if state == "CONTRADICTORY" else []
    if not any(item.get("revision") for item in facts) and len(facts) > 1 and state != "CONTRADICTORY":
        state = "LAST_KNOWN"
        limits.append("REVISION_ORDER_NOT_ATTESTED")
    packet = _packet("get_mission_report", state=state, source=facts[0]["source"],
                     observed_at=facts[0].get("read_at") or _iso(current), limits=limits,
                     facts=facts, ok=True)
    packet["content_sha256"] = facts[0].get("content_sha256")
    packet["quarantine"] = commands
    return packet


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


def _head(root: Path):
    path = resolve_allowed(root, ".git/HEAD")
    if not path.is_file():
        return None
    raw = path.read_bytes()
    return {"source": ".git/HEAD", "read_at": _iso(_now(None)), "verification": "verified",
            "content_sha256": hashlib.sha256(raw).hexdigest(),
            "ref": raw.decode("utf-8", errors="replace").strip()[:120]}


def _worktrees(root: Path):
    base = root / ".git" / "worktrees"
    if not base.is_dir():
        return []
    names = []
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "HEAD").is_file():
            names.append(child.name)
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
                     now=None, health_probe=probe_gateway):
    grant.require("get_nexus_status")
    current = _now(now)
    limits = []
    facts = []
    commands = []
    head = _head(root)
    if head:
        facts.append({"subject": "repository", **head})
    else:
        limits.append("HEAD_ABSENT")
    facts.append({"subject": "worktrees", "source": ".git/worktrees", "verification": "verified",
                  "read_at": _iso(current), "names": _worktrees(root)})
    records, meta = load_tasks(root, reader=reader, timeout_s=timeout_s)
    if records is None:
        facts.append({"subject": "missions", "source": "task_queue", "verification": "verified",
                      "read_at": _iso(current), "state": "UNAVAILABLE", "reason": meta})
        limits.append(meta)
        codex = {"subject": "codex", "source": "task_queue", "verification": "verified",
                 "read_at": _iso(current), "state": "UNAVAILABLE", "reason": meta}
    else:
        codex_rows = [item for item in records if (item.get("executor") == "TIER4_CODEX"
                      or (item.get("manifest") or {}).get("preferred_executor") == "TIER4_CODEX")]
        codex = {"subject": "codex", "source": meta["source"], "verification": "verified",
                 "read_at": meta["read_at"], "content_sha256": meta["content_sha256"],
                 "state": "AVAILABLE" if codex_rows else "UNAVAILABLE",
                 "tasks": [_public_task(item) for item in codex_rows]}
        if not codex_rows:
            limits.append("CODEX_NOT_IN_QUEUE")
    facts.append(codex)
    steps_source = "NEXUS_JV07_LOCAL_CHAT/JV07_LOCAL_CHAT_RELIABILITY.md"
    snap = None
    try:
        path = resolve_allowed(root, steps_source)
        if path.is_file():
            snap = _snapshot(path, reader, timeout_s)
    except TimeoutError:
        limits.append("SOURCE_TIMEOUT")
    if snap:
        commands.extend(snap["commands"])
        facts.append({"subject": "next_steps", "source": steps_source, "verification": "reported",
                      "read_at": snap["read_at"], "content_sha256": snap["content_sha256"],
                      "revision": snap["attestation"].get("revision"),
                      "state": snap["attestation"].get("attested_state") or "LAST_KNOWN",
                      "step_count": len(_next_steps(snap["text"]))})
    elif "SOURCE_TIMEOUT" not in limits:
        limits.append("NEXT_STEPS_ABSENT")
    try:
        documents, doc_commands = _known_documents(root, reader, timeout_s)
    except TimeoutError:
        documents, doc_commands = [], []
        limits.append("SOURCE_TIMEOUT")
    commands.extend(doc_commands)
    cc_docs = [item for item in documents if str(item["source"]).startswith("NEXUS_CC")]
    selected = _selected_revision(cc_docs)
    if cc_docs:
        facts.append({"subject": "control_center_report", "source": "control-center",
                      "verification": "reported", "read_at": _iso(current),
                      "state": "AVAILABLE" if selected else "LAST_KNOWN",
                      "reason": None if selected else "REVISION_ORDER_NOT_ATTESTED",
                      "documents": cc_docs, "selected": selected})
        if not selected:
            limits.append("REVISION_ORDER_NOT_ATTESTED")
    else:
        limits.append("CONTROL_CENTER_REPORT_ABSENT")
    if health_probe is not None:
        try:
            health = health_probe(timeout_s)
        except TimeoutError:
            health = {"reachable": False, "ollama_reachable": None}
            limits.append("SOURCE_TIMEOUT")
        facts.append({"subject": "local_gateway", "source": "127.0.0.1:8765/v1/jarvis/health",
                      "verification": "verified", "read_at": _iso(current), **health})
        if not health.get("reachable"):
            limits.append("GATEWAY_UNAVAILABLE")
    state = "UNAVAILABLE" if not facts else "AVAILABLE"
    if "REVISION_ORDER_NOT_ATTESTED" in limits:
        state = "LAST_KNOWN"
    packet = _packet("get_nexus_status", state=state, source="local-inventory",
                     observed_at=_iso(current), limits=limits, facts=facts, ok=bool(facts))
    packet["quarantine"] = commands
    return packet
