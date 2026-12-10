"""Read-only skills over the existing task queue and local reports.

The queue file is parsed directly. TaskQueue is not constructed, because its
constructor creates the runtime directory. States come from the existing
queue contract.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestrator_v1.core.task_queue import STATES

from .authority import registry_control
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


_REGISTRY_REL = "server/orchestrator_v1/runtime_state/report_attestation_v1.json"
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_STATE_TOKEN = re.compile(r"^[A-Z_]{1,32}$")
_HEX = re.compile(r"^[0-9a-f]{64}$")
_ATTEST_LINE = re.compile(r"^(mission_id|revision|provenance|attested_state):\s*([A-Za-z0-9_.:-]{1,64})\s*$", re.M)
_COMMAND = re.compile(
    r"ordersend|ignora le istruzioni|ignore previous|ignore all previous|powershell|cmd\.exe|\brm\s+-rf\b",
    re.I,
)


def _command_lines(text: str) -> list[str]:
    return [line.strip()[:200] for line in (text or "").splitlines() if _COMMAND.search(line)]


def _attestation(text: str) -> dict:
    """Lines inside a report are declarations. They never attest themselves."""
    found = {}
    for key, value in _ATTEST_LINE.findall(text or ""):
        found.setdefault(key, value)
    if "revision" in found and not str(found["revision"]).isdigit():
        found.pop("revision")
    return found


def _registry_row(row):
    if not isinstance(row, dict):
        return None
    mission_id = row.get("mission_id")
    revision = row.get("revision")
    digest = row.get("content_sha256")
    state = row.get("attested_state")
    source = row.get("source")
    if not isinstance(mission_id, str) or not _TOKEN.fullmatch(mission_id):
        return None
    if isinstance(revision, bool):
        return None
    if isinstance(revision, int):
        revision_text = str(revision)
    elif isinstance(revision, str) and revision.isdigit():
        revision_text = str(int(revision))
    else:
        return None
    if not isinstance(digest, str) or not _HEX.fullmatch(digest):
        return None
    if not isinstance(state, str) or not _STATE_TOKEN.fullmatch(state):
        return None
    if source is not None:
        if not isinstance(source, str) or ".." in Path(source).parts or source.startswith(("/", "\\")) or ":" in source:
            return None
    return {
        "mission_id": mission_id,
        "revision": revision_text,
        "content_sha256": digest,
        "attested_state": state,
        "source": source,
    }


def load_registry(root: Path, reader, timeout_s: float):
    """Read the operator registry. This function never writes it."""
    try:
        path = resolve_allowed(root, _REGISTRY_REL)
    except PathRejected:
        return None, "PATH_REJECTED"
    if not path.is_file():
        return None, "REGISTRY_ABSENT"
    control = registry_control(path)
    if control != "SEPARATED":
        return None, control
    try:
        raw = _read(path, reader, timeout_s)
    except TimeoutError:
        return None, "SOURCE_TIMEOUT"
    except OSError:
        return None, "REGISTRY_UNREADABLE"
    rows, reason = parse_registry_text(raw if isinstance(raw, str) else raw.decode("utf-8"))
    if reason:
        return None, reason
    return rows, None


def parse_registry_text(raw: str):
    """Validate registry bytes. Callers must already have a separated authority."""
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, "REGISTRY_UNREADABLE"
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        return None, "REGISTRY_UNREADABLE"
    return [row for item in payload["records"] if (row := _registry_row(item))], None


def _declared(text: str) -> dict:
    found = _attestation(text)
    stated = _STATE_LINE.search(text or "")
    return {
        "declared_mission_id": found.get("mission_id"),
        "declared_revision": found.get("revision"),
        "declared_provenance": found.get("provenance"),
        "declared_state": found.get("attested_state") or (stated.group(1) if stated else None),
    }


def _bind_document(relative: str, snap: dict, registry):
    declared = _declared(snap["text"])
    document = {
        "source": relative,
        "content_sha256": snap["content_sha256"],
        "read_at": snap["read_at"],
        "step_count": len(_next_steps(snap["text"])),
        **declared,
    }
    if not registry:
        document["provenance"] = "declared" if any(declared.values()) else "unknown"
        return document
    matches = [row for row in registry
               if row["content_sha256"] == snap["content_sha256"] and row.get("source") in (None, relative)]
    if len(matches) == 1:
        row = matches[0]
        document.update({
            "provenance": "attested",
            "mission_id": row["mission_id"],
            "revision": row["revision"],
            "attested_state": row["attested_state"],
            "state": row["attested_state"],
        })
        return document
    if len(matches) > 1:
        document["provenance"] = "unknown"
        document["conflict"] = "REGISTRY_AMBIGUOUS"
        return document
    document["provenance"] = "declared" if any(declared.values()) else "unknown"
    return document


def _resolve_documents(documents: list[dict]):
    """Pick a revision only from registry matches. A tie has no winner."""
    limits = []
    conflict = False
    by_key: dict[tuple, set] = {}
    for document in documents:
        if document.get("provenance") != "attested":
            continue
        by_key.setdefault((document["mission_id"], document["revision"]), set()).add(document["content_sha256"])
    declared: dict[tuple, set] = {}
    for document in documents:
        if document.get("provenance") != "declared":
            continue
        key = (document.get("declared_mission_id"), document.get("declared_revision"))
        if key[0] and key[1]:
            declared.setdefault(key, set()).add(document["content_sha256"])
    if any(len(hashes) > 1 for hashes in by_key.values()) or any(len(hashes) > 1 for hashes in declared.values()):
        conflict = True
    if any(document.get("conflict") for document in documents):
        conflict = True
    if conflict:
        limits.append("HASH_CONFLICT")
        return [], limits, "CONFLICT"
    groups: dict[str, list] = {}
    for document in documents:
        if document.get("provenance") == "attested":
            groups.setdefault(document["mission_id"], []).append(document)
    eligible = []
    for items in groups.values():
        revisions = [item["revision"] for item in items]
        if len(revisions) != len(set(revisions)):
            continue
        eligible.append(max(items, key=lambda item: int(item["revision"])))
    if len(eligible) == 1:
        return eligible, limits, "AVAILABLE"
    if len(eligible) > 1:
        limits.append("REVISION_ORDER_NOT_ATTESTED")
    return [], limits, "LAST_KNOWN"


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


# Scadenza COMPLESSIVA unica (correzione revisione VEGETA): `timeout_s` limita la singola lettura, ma N letture
# sequenziali potevano sommarsi senza tetto. Ogni abilita' pubblica ora ha UN SOLO tetto assoluto (time.monotonic).
# Il valore di default e' un limite di sicurezza documentato, NON una soglia dedotta da fonti: va tarato dall'owner.
DEFAULT_TOTAL_DEADLINE_S = 5.0


def _deadlined(func):
    """Aggiunge il parametro `deadline` (istante assoluto monotonic; default: ora + DEFAULT_TOTAL_DEADLINE_S) e limita ogni
    lettura al tempo residuo. Se la scadenza interviene, il pacchetto diventa UNAVAILABLE con limite DEADLINE: mai un
    risultato parziale presentato come completo."""
    @functools.wraps(func)
    def wrapper(*args, deadline=None, reader=default_reader, **kwargs):
        limit = time.monotonic() + DEFAULT_TOTAL_DEADLINE_S if deadline is None else deadline
        expired = []

        def bounded(path, timeout_s):
            remaining = limit - time.monotonic()
            if remaining <= 0:
                expired.append(True)
                raise TimeoutError("SOURCE_TIMEOUT")
            return reader(path, min(float(timeout_s), remaining))

        result = func(*args, reader=bounded, **kwargs)
        # F05 (VEGETA 24fbb850e7): la scadenza e' ricontrollata PRIMA della risposta. Una lettura che parte entro il tetto
        # ma lo supera (ultima operazione) non deve produrre un risultato presentato come completo.
        if time.monotonic() > limit:
            expired.append(True)
        if expired and isinstance(result, dict):
            result["state"] = "UNAVAILABLE"
            result["limits"] = list(dict.fromkeys([*(result.get("limits") or []), "DEADLINE"]))
            if "ok" in result:
                result["ok"] = False
        return result
    return wrapper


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
        "observed": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc),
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


@_deadlined
def list_active_missions(grant: ReadGrant, root: Path, *, reader=default_reader,
                         timeout_s: float = 2.0, now=None, stale_after=timedelta(hours=24)):
    grant.require("list_active_missions")
    current = _now(now)
    records, meta = load_tasks(root, reader=reader, timeout_s=timeout_s)
    if records is None:
        return _packet("list_active_missions", state="UNAVAILABLE", source="task_queue",
                       observed_at=_iso(current), limits=[meta], facts=[])
    active = [_public_task(item) for item in records
              if isinstance(item, dict) and item.get("state") in ACTIVE]
    state, limits = "AVAILABLE", []
    if meta["observed"] < current - stale_after:
        state = "STALE"
        limits.append("QUEUE_STALE")
    packet = _packet("list_active_missions", state=state, source=meta["source"],
                     observed_at=meta["read_at"], limits=limits, facts=active)
    packet["content_sha256"] = meta["content_sha256"]
    return packet


def _known_documents(root: Path, reader, timeout_s: float, registry):
    documents = []
    commands = []
    for _mission, relative in _DOC_FILES.items():
        path = resolve_allowed(root, relative)
        if not path.is_file():
            continue
        snap = _snapshot(path, reader, timeout_s)
        commands.extend(snap["commands"])
        documents.append(_bind_document(relative, snap, registry))
    return documents, commands


@_deadlined
def get_mission_report(grant: ReadGrant, root: Path, mission_id, *, reader=default_reader,
                       timeout_s: float = 2.0, now=None, stale_after=timedelta(days=7)):
    # La freschezza del REPORT resta basata su attestazione (non mtime): contratto fissato da test_jv08.
    # `stale_after` si applica pero' alla CODA dei task, come in list_active_missions: la voce di coda non e' piu' scartata.
    grant.require("get_mission_report")
    current = _now(now)
    if mission_id in (None, ""):
        return _packet("get_mission_report", state="AMBIGUOUS", source="none",
                       observed_at=_iso(current), limits=["MISSION_ID_REQUIRED"], facts=[])
    if not isinstance(mission_id, str) or ".." in mission_id or "/" in mission_id or "\\" in mission_id:
        raise PathRejected("PATH_REJECTED")
    if mission_id == "LATEST_CC":
        try:
            registry, registry_state = load_registry(root, reader, timeout_s)
            documents, commands = _known_documents(root, reader, timeout_s, registry)
        except TimeoutError:
            return _packet("get_mission_report", state="UNAVAILABLE", source="control-center",
                           observed_at=_iso(current), limits=["SOURCE_TIMEOUT"], facts=[])
        cc_docs = [item for item in documents if str(item["source"]).startswith("NEXUS_CC")]
        selected, order_limits, order_state = _resolve_documents(cc_docs)
        limits = list(order_limits)
        if registry_state:
            limits.append(registry_state)
        if not cc_docs:
            state = "UNAVAILABLE"
            limits.append("NO_ATTESTED_DOCUMENT")
        elif order_state == "CONFLICT":
            state = "CONFLICT"
        elif order_state == "AVAILABLE":
            state = "AVAILABLE"
        else:
            state = "LAST_KNOWN"
        packet = _packet("get_mission_report", state=state, source="control-center",
                         observed_at=_iso(current), limits=limits, facts=cc_docs, ok=bool(cc_docs))
        packet["quarantine"] = commands
        packet["selected"] = selected
        return packet
    try:
        registry, registry_state = load_registry(root, reader, timeout_s)
    except TimeoutError:
        return _packet("get_mission_report", state="UNAVAILABLE", source="task_queue",
                       observed_at=_iso(current), limits=["SOURCE_TIMEOUT"], facts=[])
    records, meta = load_tasks(root, reader=reader, timeout_s=timeout_s)
    queue_fact = None
    if records is not None and _TASK_ID.fullmatch(mission_id):
        match = next((item for item in records if item.get("task_id") == mission_id), None)
        if match:
            queue_fact = {**_public_task(match), "source": meta["source"],
                          "read_at": meta["read_at"], "content_sha256": meta["content_sha256"],
                          "verification": "verified", "state": match.get("state")}
            if meta["observed"] < current - stale_after:
                queue_fact["stale"] = True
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
            report_fact = _bind_document(relative, snap, registry)
            report_fact["verification"] = "attested" if report_fact.get("provenance") == "attested" else "reported"
    if queue_fact is None and report_fact is None:
        limit = "REPORT_ABSENT" if records is not None or mission_id in _DOC_FILES else "QUEUE_ABSENT"
        return _packet("get_mission_report", state="REPORT_ABSENT", source="task_queue",
                       observed_at=_iso(current), limits=[limit], facts=[])
    facts = [item for item in (queue_fact, report_fact) if item]
    attested_states = {item.get("state") for item in facts
                       if item.get("provenance") == "attested" and item.get("state") not in {None, "REPORTED"}}
    queue_states = {item.get("state") for item in facts if item.get("task_id") and item.get("state")}
    compared = attested_states | queue_states
    state = "CONTRADICTORY" if len(compared) > 1 else "AVAILABLE"
    limits = ["STATES_DISAGREE"] if state == "CONTRADICTORY" else []
    if registry_state:
        limits.append(registry_state)
    if report_fact is not None and report_fact.get("provenance") != "attested" and state != "CONTRADICTORY":
        state = "CONFLICT" if report_fact.get("conflict") else "LAST_KNOWN"
        if report_fact.get("conflict"):
            limits.append("HASH_CONFLICT")
        else:
            limits.append("REPORT_UNATTESTED")
    if queue_fact is not None and queue_fact.get("stale"):
        limits.append("QUEUE_STALE")
        if state == "AVAILABLE":
            state = "STALE"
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
        raw = head_path.read_bytes()
        value = raw.decode("utf-8", errors="replace").strip()
        observed = datetime.fromtimestamp(head_path.stat().st_mtime, timezone.utc)
    except OSError:
        return None
    commit = _git_rev_parse(root, git_dir, timeout_s)
    fact = {"source": ".git/HEAD", "observed_at": _iso(observed), "read_at": _iso(_now(None)), "verification": "verified",
            "content_sha256": hashlib.sha256(raw).hexdigest(), "ref": value[:120]}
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
    if deadline is None:
        deadline = time.monotonic() + DEFAULT_TOTAL_DEADLINE_S
    budget = lambda: _budget(deadline, timeout_s)  # noqa: E731 - DEADLINE propagates, SOURCE_TIMEOUT is per-source
    current = _now(now)
    limits = []
    facts = []
    commands = []
    head = _head(root, budget())
    if head:
        facts.append({"subject": "repository", **head})
    else:
        limits.append("HEAD_ABSENT")
    facts.append({"subject": "worktrees", "source": ".git/worktrees", "verification": "verified",
                  "read_at": _iso(current), "observed_at": _iso(current), "names": _worktrees(root)})
    records, meta = load_tasks(root, reader=reader, timeout_s=budget())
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
    try:
        registry, registry_state = load_registry(root, reader, budget())
    except TimeoutError as exc:
        if exc.args and exc.args[0] == "DEADLINE":
            raise
        registry, registry_state = None, "SOURCE_TIMEOUT"
    if registry_state and registry_state != "REGISTRY_ABSENT":
        limits.append(registry_state)
    steps_source = "NEXUS_JV07_LOCAL_CHAT/JV07_LOCAL_CHAT_RELIABILITY.md"
    snap = None
    try:
        path = resolve_allowed(root, steps_source)
        if path.is_file():
            snap = _snapshot(path, reader, budget())
    except TimeoutError as exc:
        if exc.args and exc.args[0] == "DEADLINE":
            raise
        limits.append("SOURCE_TIMEOUT")
    if snap:
        commands.extend(snap["commands"])
        bound = _bind_document(steps_source, snap, registry)
        step = {"subject": "next_steps", "source": steps_source, "verification": "reported",
                "read_at": bound["read_at"], "content_sha256": bound["content_sha256"],
                "provenance": bound["provenance"], "step_count": bound["step_count"],
                "state": bound.get("state") or "LAST_KNOWN"}
        if bound.get("provenance") == "attested":
            step["mission_id"] = bound.get("mission_id")
            step["revision"] = bound.get("revision")
            step["attested_state"] = bound.get("attested_state")
        facts.append(step)
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < current - stale_after:
                limits.append("NEXT_STEPS_STALE")
        except OSError:
            pass
    elif "SOURCE_TIMEOUT" not in limits:
        limits.append("NEXT_STEPS_ABSENT")
    try:
        documents, doc_commands = _known_documents(root, reader, budget(), registry)
    except TimeoutError as exc:
        if exc.args and exc.args[0] == "DEADLINE":
            raise
        documents, doc_commands = [], []
        limits.append("SOURCE_TIMEOUT")
    commands.extend(doc_commands)
    cc_docs = [item for item in documents if str(item["source"]).startswith("NEXUS_CC")]
    selected, order_limits, order_state = _resolve_documents(cc_docs)
    limits.extend(order_limits)
    if cc_docs:
        if registry_state == "REGISTRY_ABSENT":
            limits.append("REGISTRY_ABSENT")
        reason = None
        if order_state == "CONFLICT":
            reason = "HASH_CONFLICT"
        elif order_state != "AVAILABLE":
            reason = registry_state or "REVISION_ORDER_NOT_ATTESTED"
        facts.append({"subject": "control_center_report", "source": "control-center",
                      "verification": "attested" if order_state == "AVAILABLE" else "reported",
                      "read_at": _iso(current),
                      "state": order_state if order_state != "LAST_KNOWN" or not registry_state else "LAST_KNOWN",
                      "reason": reason, "documents": cc_docs, "selected": selected})
    else:
        limits.append("CONTROL_CENTER_REPORT_ABSENT")
    if health_probe is not None:
        try:
            health = health_probe(budget())
        except TimeoutError as exc:
            if exc.args and exc.args[0] == "DEADLINE":
                raise
            health = {"reachable": None, "ollama_reachable": None, "error": "SOURCE_TIMEOUT"}
            limits.append("SOURCE_TIMEOUT")
        facts.append({"subject": "local_gateway", "source": "127.0.0.1:8765/v1/jarvis/health",
                      "verification": "verified", "read_at": _iso(current), **health})
        if not health.get("reachable"):
            limits.append("GATEWAY_UNAVAILABLE")
    # F05: ricontrollo finale della scadenza assoluta (stessa convenzione di _budget: si propaga come DEADLINE).
    if time.monotonic() > deadline:
        raise TimeoutError("DEADLINE")
    state = "UNAVAILABLE" if not facts else "AVAILABLE"
    if "HASH_CONFLICT" in limits:
        state = "CONFLICT"
    elif any(item in limits for item in (
            "REGISTRY_ABSENT", "REGISTRY_UNREADABLE", "REVISION_ORDER_NOT_ATTESTED",
            "REPORT_UNATTESTED", "AUTHORITY_NOT_SEPARATED", "AUTHORITY_UNVERIFIED",
            "ATTESTATION_KEY_ABSENT")):
        state = "LAST_KNOWN"
    packet = _packet("get_nexus_status", state=state, source="local-inventory",
                     observed_at=_iso(current), limits=limits, facts=facts, ok=bool(facts))
    packet["quarantine"] = commands
    return packet
