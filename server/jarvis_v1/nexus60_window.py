"""Bounded continuation for NEXUS 60. One existing dispatcher, then it stops.

The authorization set is this operation only. Trading, GOKU, Telegram and the
rest of the historical backlog are refused before their files are read.
Queue writes and ledger appends stay separate calls.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.local_harness import OPENCODE, aider_command
from jarvis_v1.operational_cycle import _manifest
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.orchestrator import Orchestrator
from orchestrator_v1.core.resource_lease import lease_state

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
CONTINUATION = DOCS / "continuation"
RADAR = ROOT / "NEXUS_AGENT_RADAR_07" / "RUNNER.py"
OPENCODE_PACKAGE = Path(
    r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\opencode"
    r"\node_modules\opencode-ai\package.json")
OPENCODE_CONFIG = Path(r"C:\Users\User\.config\opencode\opencode.jsonc")

AUTHORIZED = (
    "TASK_BACKLOG_AIDER_FILE_PARAMETER",
    "TASK_BACKLOG_OPENCODE_LOCAL_PROVIDER",
    "TASK_EXECUTOR_AVAILABILITY",
    "TASK_QUEUE_LEDGER_RECOVERY",
)
REFUSED = ("TASK_BACKLOG_TRADING_LIVE", "TASK_BACKLOG_GOKU_BUNDLE")
MISSION = "NEXUS-60-WINDOW"


def _result(success: bool, output: dict, evidence: str, errors: list[str] | None = None) -> dict:
    target = Path(evidence)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = {"model_calls": 0, "premium_calls": 0, **output}
    target.write_text(json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "success": success,
        "output": body,
        "errors": errors or [],
        "files_read": [],
        "files_changed": [str(target)],
        "tools_or_commands": [body.get("tool", "nexus60_window")],
    }


def verify_aider_file_parameter(evidence: str) -> dict:
    bare = aider_command("bounded check", map_tokens="0")
    filed = aider_command("bounded check", map_tokens="0", source_file="clamp.py")
    radar = RADAR.read_text(encoding="utf-8") if RADAR.is_file() else ""
    file_index = filed.index("--file")
    configuration_ok = filed[file_index + 1] == "clamp.py" and "--file" not in bare
    radar_names_file = '"--file", "average.py"' in radar
    rejected = False
    try:
        aider_command("bounded check", source_file="../clamp.py")
    except ValueError:
        rejected = True
    return _result(configuration_ok and radar_names_file and rejected, {
        "tool": "verify_aider_file_parameter",
        "configuration": "PASS" if configuration_ok else "FAIL",
        "radar_file_flag": "average.py" if radar_names_file else "ABSENT",
        "bare_command_includes_file": "--file" in bare,
        "corrected_command_includes_file": "--file" in filed,
        "parent_path_rejected": rejected,
        "coding_demonstrated": False,
        "aider_executed": False,
    }, evidence, [] if configuration_ok and radar_names_file and rejected else ["aider file parameter mismatch"])


def inspect_opencode_provider(evidence: str) -> dict:
    version = None
    if OPENCODE_PACKAGE.is_file():
        version = json.loads(OPENCODE_PACKAGE.read_text(encoding="utf-8")).get("version")
    binary_version = _opencode_version()
    config_keys = []
    if OPENCODE_CONFIG.is_file():
        text = OPENCODE_CONFIG.read_text(encoding="utf-8")
        config_keys = [key for key in ("$schema", "provider", "model") if key in text]
    modules = OPENCODE_PACKAGE.parent.parent
    ollama_module = any("ollama" in path.name.lower() for path in modules.iterdir()) if modules.is_dir() else False
    api = _probe_http("http://127.0.0.1:11434/api/tags")
    configuration = "ABSENT" if "provider" not in config_keys and not ollama_module else "PRESENT"
    return _result(True, {
        "tool": "inspect_opencode_provider",
        "binary_present": OPENCODE.is_file(),
        "package_version": version,
        "binary_version": binary_version,
        "connectivity": "REACHABLE" if api else "UNREACHABLE",
        "configuration": configuration,
        "config_keys": config_keys,
        "ollama_module_present": ollama_module,
        "functional_success": "NOT_EXECUTED",
        "cloud_called": False,
    }, evidence)


def probe_executor_availability(evidence: str) -> dict:
    executors = {
        "claude_code": _executor("claude"),
        "cursor_cli": _executor("agent"),
        "codex": _executor("codex"),
        "ollama": {
            "presence": shutil.which("ollama") is not None,
            "reachability": "REACHABLE" if _probe_http("http://127.0.0.1:11434/api/tags") else "UNREACHABLE",
            "authentication": "NOT_APPLICABLE",
            "authorization": "LOCAL_MODEL_KEPT",
            "qualification": "NOT_QUALIFIED_AS_DISPATCH_EXECUTOR",
            "invoked": False,
        },
    }
    held = lease_state()
    return _result(True, {
        "tool": "probe_executor_availability",
        "executors": executors,
        "lease": held.get("state"),
        "lease_taken": False,
        "premium_invoked": False,
        "metatester": _count("terminal64.exe") + _count("metatester64.exe"),
        "teamviewer_service": _count("TeamViewer_Service.exe"),
    }, evidence)


def reconcile_queue_ledger(queue_path: str, ledger_path: str, evidence: str) -> dict:
    report = reconcile(Path(queue_path), Path(ledger_path))
    return _result(True, {"tool": "reconcile_queue_ledger", **report}, evidence)


def reconcile(queue_path: Path, ledger_path: Path) -> dict:
    queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.is_file() else {}
    events = _events(ledger_path)
    expected = {"COMPLETED": "TASK_COMPLETED", "FAILED": "TASK_FAILED", "BLOCKED": "TASK_BLOCKED"}
    gaps = []
    for record in queue.values():
        kinds = [event["event_type"] for event in events if event.get("task_id") == record["task_id"]]
        terminal = expected.get(record["state"])
        if terminal and terminal not in kinds:
            gaps.append({"task_id": record["task_id"], "state": record["state"], "missing_event": terminal})
    return {
        "atomic": False,
        "atomicity_demonstrated": False,
        "gaps": gaps,
        "queue_tasks": len(queue),
        "ledger_events": len(events),
        "reason": "TaskQueue._save and EventLedger.append are separate calls",
    }


class LedgerProjection:
    """Ledger persistence and the morning-page projection are different steps."""

    def __init__(self, ledger_path: Path, projection_path: Path):
        self.ledger_path = Path(ledger_path)
        self.projection_path = Path(projection_path)
        self.applied = 0
        if self.projection_path.is_file():
            stored = json.loads(self.projection_path.read_text(encoding="utf-8"))
            self.applied = int(stored.get("applied_events") or 0)

    def pending(self) -> list[dict]:
        return _events(self.ledger_path)[self.applied:]

    def project(self) -> dict:
        events = _events(self.ledger_path)
        pending = events[self.applied:]
        self.applied = len(events)
        body = {
            "applied_events": self.applied,
            "newly_projected": len(pending),
            "event_types": [event["event_type"] for event in events],
            "tasks": sorted({event.get("task_id") for event in events if event.get("task_id")}),
        }
        self.projection_path.parent.mkdir(parents=True, exist_ok=True)
        self.projection_path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
        return body


def git_oid(root: Path | None = None) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(root or ROOT),
        capture_output=True, text=True, timeout=15, check=False)
    oid = (proc.stdout or "").strip().lower()
    if len(oid) != 40 or any(character not in "0123456789abcdef" for character in oid):
        raise RuntimeError("git identity is not a 40-character oid")
    return oid


def run_window(workspace: Path) -> dict:
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    base_oid = git_oid()
    queue_path = workspace / "queue.json"
    ledger_path = workspace / "ledger.jsonl"
    orch = Orchestrator(queue_path=str(queue_path), ledger_path=str(ledger_path))
    created = {}
    for task_id in (*REFUSED, *AUTHORIZED):
        task_id_out, was_created = _submit(orch, task_id, workspace, queue_path, ledger_path)
        created[task_id_out] = was_created
    again, duplicate_created = _submit(orch, AUTHORIZED[0], workspace, queue_path, ledger_path)
    dispatcher = _dispatcher(orch)
    first = dispatcher.run_once()
    stopped = dispatcher.stop()
    remaining_after_stop = [
        record["task_id"] for record in orch.queue._load().values()
        if record["state"] in ("QUEUED", "WAITING_DEPENDENCY")]
    resumed = _dispatcher(orch)
    resumed_steps = 0
    while resumed_steps < 8 and resumed.run_once():
        resumed_steps += 1
    resumed_stop = resumed.stop()
    empty = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2)
    empty_started = empty.start()
    empty_stopped = empty.stop()
    states = {task_id: orch.queue.get(task_id)["state"] for task_id in (*REFUSED, *AUTHORIZED)}
    projection = LedgerProjection(ledger_path, workspace / "projection.json")
    pending_before = len(projection.pending())
    projected = projection.project()
    pending_after = len(projection.pending())
    watcher = DeliveryWatcher(ledger_path, workspace / "watcher.json")
    observed = watcher.poll()
    released = watcher.release_next(observed)
    final = reconcile(queue_path, ledger_path)
    refused_started = [
        event["task_id"] for event in _events(ledger_path)
        if event.get("task_id") in REFUSED and event["event_type"] == "TASK_STARTED"]
    report = {
        "mission_id": MISSION,
        "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S Europe/Rome"),
        "base_oid": base_oid,
        "source_sha256": _source_digest(),
        "states": states,
        "refused_started": refused_started,
        "duplicate_created": duplicate_created,
        "duplicate_task": again,
        "first_claim": first,
        "stopped": stopped,
        "remaining_after_stop": remaining_after_stop,
        "resumed_steps": resumed_steps,
        "resumed_stop": resumed_stop,
        "thread_started": empty_started,
        "thread_stopped": empty_stopped,
        "pending_before_projection": pending_before,
        "projected_events": projected["applied_events"],
        "pending_after_projection": pending_after,
        "watcher_approved": any(event.get("approved_by_watcher") is True for event in observed),
        "released_next": released,
        "next_started": False,
        "reconciliation": final,
        "manual_interventions": 0,
        "model_calls": 0,
        "premium_calls": 0,
        "elapsed_s": round(time.perf_counter() - started, 3),
        "standing_service": False,
        "windows_autostart": False,
    }
    (workspace / "run.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def morning_page(report: dict, workspace: Path, prior: dict) -> str:
    states = report["states"]
    lines = [
        "# NEXUS 60 — riepilogo cumulativo",
        "",
        f"Misura: {report['measured_at']}. Base OID: `{report['base_oid']}`.",
        "Il Control Center resta la proiezione research-memory. Questa pagina legge la proiezione del ledger, non una seconda dashboard.",
        "",
        "## Missione precedente preservata",
        "",
        f"- NEXUS-60-JUDGE: reviewer {prior.get('review_decision')}, "
        f"checkpoint invariato, chiamate modello {prior.get('model_calls')}.",
        "",
        "## Attività di questa finestra",
        "",
        f"- Eseguite: {', '.join(task for task, state in states.items() if state == 'COMPLETED') or 'nessuna'}.",
        f"- Fallite: {', '.join(task for task, state in states.items() if state == 'FAILED') or 'nessuna'}.",
        f"- Rifiutate prima dell'esecuzione: {', '.join(task for task, state in states.items() if state == 'BLOCKED') or 'nessuna'}.",
        f"- Interventi manuali fra le attività: {report['manual_interventions']}.",
        f"- Chiamate modello: {report['model_calls']}. Chiamate premium: {report['premium_calls']}.",
        f"- Tempo della finestra: {report['elapsed_s']} s. Servizio permanente: {report['standing_service']}.",
        "",
        "## Dispatcher",
        "",
        f"- Prima acquisizione: {report['first_claim']}. Arresto: {report['stopped']}.",
        f"- Rimaste in coda all'arresto: {report['remaining_after_stop']}.",
        f"- Ripresa: {report['resumed_steps']} passi, arresto {report['resumed_stop']}.",
        f"- Thread avviato e fermato sulla coda vuota: {report['thread_started']} / {report['thread_stopped']}.",
        f"- Duplicato di Aider creato: {report['duplicate_created']}.",
        f"- Eventi persistiti e non ancora proiettati, prima del passo di proiezione: {report['pending_before_projection']}.",
        f"- Dopo la proiezione: {report['pending_after_projection']}.",
        f"- Coda e ledger atomici: {report['reconciliation']['atomic']}. Scarti: {report['reconciliation']['gaps']}.",
        f"- Watcher approved: {report['watcher_approved']}. Prossima attività avviata: {report['next_started']}.",
        "",
        "## Limiti",
        "",
        "- Launcher V2 non è stato creato. Il percorso usato è DurableQueueDispatcher.start/stop.",
        "- Nessun avvio automatico di Windows.",
        "- La capacità di coding di Aider e il successo funzionale di OpenCode non sono stati dimostrati.",
        "- Claude, Cursor e Codex non sono stati invocati.",
        "- I piani JV-ORCH nel Vault sono documenti. Gli script launch delle ricerche non avviano questo dispatcher.",
        "- Il candidato Master Unification non è stato modificato. Ammissione prima della lettura, lease non acquisito, identità uguale all'OID Git completo.",
        "",
        "## Esiti misurati",
        "",
    ]
    for name in (
        "TASK_BACKLOG_AIDER_FILE_PARAMETER.evidence.json",
        "TASK_BACKLOG_OPENCODE_LOCAL_PROVIDER.evidence.json",
        "TASK_EXECUTOR_AVAILABILITY.evidence.json",
        "TASK_QUEUE_LEDGER_RECOVERY.evidence.json",
    ):
        path = Path(workspace) / name
        if not path.is_file():
            continue
        body = json.loads(path.read_text(encoding="utf-8"))
        if name.startswith("TASK_BACKLOG_AIDER"):
            lines.append(
                f"- Aider: configurazione {body['configuration']}, flag RADAR {body['radar_file_flag']}, "
                f"coding dimostrato {body['coding_demonstrated']}.")
        elif name.startswith("TASK_BACKLOG_OPENCODE"):
            lines.append(
                f"- OpenCode {body['package_version']}: connettività {body['connectivity']}, "
                f"configurazione {body['configuration']}, successo funzionale {body['functional_success']}.")
        elif name.startswith("TASK_EXECUTOR"):
            for key, item in body["executors"].items():
                lines.append(
                    f"- {key}: presenza {item['presence']}, raggiungibilità {item['reachability']}, "
                    f"autenticazione {item['authentication']}, qualificazione {item['qualification']}.")
            lines.append(f"- Lease {body['lease']}, acquisito {body['lease_taken']}. MetaTester {body['metatester']}. TeamViewer service {body['teamviewer_service']}.")
        else:
            lines.append(
                f"- Riconciliazione: atomica {body['atomic']}, scarti {len(body['gaps'])}.")
    lines.append("")
    return "\n".join(lines)


def publish(report: dict, workspace: Path) -> None:
    CONTINUATION.mkdir(parents=True, exist_ok=True)
    for name in ("queue.json", "ledger.jsonl", "run.json", "projection.json", "watcher.json"):
        source = Path(workspace) / name
        if source.is_file():
            (CONTINUATION / name).write_bytes(source.read_bytes())
    for path in Path(workspace).glob("*.evidence.json"):
        (CONTINUATION / path.name).write_bytes(path.read_bytes())
    prior_path = DOCS / "run.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8")) if prior_path.is_file() else {}
    page = morning_page(report, workspace, prior)
    (CONTINUATION / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (CONTINUATION / "NEXUS_60_CUMULATIVE.md").write_text(page, encoding="utf-8")
    lines = [f"measured_at={report['measured_at']}", f"base_oid={report['base_oid']}"]
    for path in sorted(CONTINUATION.iterdir()):
        if path.is_file() and path.name != "MANIFEST.txt":
            lines.append(f"{path.name} sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")
    (CONTINUATION / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _submit(orch: Orchestrator, task_id: str, workspace: Path, queue_path: Path, ledger_path: Path):
    evidence = workspace / f"{task_id}.evidence.json"
    action, params = {
        "TASK_BACKLOG_AIDER_FILE_PARAMETER": ("verify_aider_file_parameter", {"evidence": str(evidence)}),
        "TASK_BACKLOG_OPENCODE_LOCAL_PROVIDER": ("inspect_opencode_provider", {"evidence": str(evidence)}),
        "TASK_EXECUTOR_AVAILABILITY": ("probe_executor_availability", {"evidence": str(evidence)}),
        "TASK_QUEUE_LEDGER_RECOVERY": ("reconcile_queue_ledger", {
            "queue_path": str(queue_path), "ledger_path": str(ledger_path), "evidence": str(evidence),
        }),
    }.get(task_id, ("check_files_exist", {"paths": ["contracts/task-manifest.schema.json"]}))
    manifest = _manifest({
        "task_id": task_id, "title": task_id, "objective": task_id,
        "fixture": "server/jarvis_v1/nexus60_window.py", "mission_id": MISSION,
    })
    return orch.submit_idempotent(
        manifest, idempotency_scope="nexus-60-window", idempotency_key=task_id,
        action=action, action_params=params)


def _dispatcher(orch: Orchestrator) -> DurableQueueDispatcher:
    return DurableQueueDispatcher(
        orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2,
        admit=lambda task_id: task_id in AUTHORIZED)


def _events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _source_digest() -> str:
    digest = hashlib.sha256()
    for relative in (
        "server/jarvis_v1/nexus60_window.py",
        "server/jarvis_v1/local_harness.py",
        "server/orchestrator_v1/core/dispatcher.py",
    ):
        digest.update((ROOT / relative).read_bytes())
    return digest.hexdigest()


def _probe_http(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except (OSError, TimeoutError):
        return False


def _opencode_version() -> str | None:
    if not OPENCODE.is_file():
        return None
    try:
        proc = subprocess.run(
            [str(OPENCODE), "--version"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (proc.stdout or proc.stderr or "").strip().splitlines()
    return text[-1][:80] if text else None


def _executor(name: str) -> dict:
    present = shutil.which(name) is not None
    auth_file = Path.home() / ".claude.json"
    return {
        "presence": present,
        "reachability": "NOT_PROBED",
        "authentication": "FILE_PRESENT" if name == "claude" and auth_file.is_file() else "NOT_READ",
        "authorization": "NOT_IN_PERIMETER",
        "qualification": "NOT_QUALIFIED",
        "invoked": False,
    }


def _count(image: str) -> int:
    proc = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, timeout=20, check=False)
    text = proc.stdout or ""
    if "INFO:" in text:
        return 0
    return sum(1 for line in text.splitlines() if image.lower() in line.lower())


def main() -> int:
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-window"
    report = run_window(workspace)
    publish(report, workspace)
    print(json.dumps({
        "states": report["states"],
        "manual_interventions": report["manual_interventions"],
        "atomic": report["reconciliation"]["atomic"],
        "model_calls": report["model_calls"],
        "base_oid": report["base_oid"],
    }, sort_keys=True))
    completed = [task for task, state in report["states"].items() if state == "COMPLETED"]
    refused = [task for task, state in report["states"].items() if state == "BLOCKED"]
    return 0 if len(completed) >= 3 and refused and report["manual_interventions"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
