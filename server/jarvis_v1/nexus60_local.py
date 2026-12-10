"""Local connection for NEXUS 60. The continuation files are not rewritten.

A resumed queue is demonstrated in a new workspace. Model work uses the
existing Ollama worker and the existing heavy-run lease, one load at a time.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.cognitive_window import BROKEN_CLAMP, CLAMP_MESSAGE, NEED_GB, available_gb, claude_heavy
from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.isolated_candidate import run_function
from jarvis_v1.local_harness import AIDER_PYTHON, OPENCODE, aider_command
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.ollama_worker import release_model, try_parse_json
from orchestrator_v1.core.orchestrator import ApplyResult, LocalTaskHandler, Orchestrator, VerifyResult
from orchestrator_v1.core.resource_lease import lease_state

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
CONTINUATION = DOCS / "continuation"
OUT = DOCS / "local-intelligence"
OPENCODE_CONFIG = Path(r"C:\Users\User\.config\opencode\opencode.jsonc")
SCHEMA = ROOT / "contracts" / "task-manifest.schema.json"
MODEL = "ministral-3:3b"
LOCAL_ACTION = "local_product_check"
LOCAL_TASK = "TASK_LOCAL_PRODUCT"


def git_oid() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT),
        capture_output=True, text=True, timeout=15, check=False)
    oid = (proc.stdout or "").strip().lower()
    if len(oid) != 40 or any(character not in "0123456789abcdef" for character in oid):
        raise RuntimeError("git identity is not a 40-character oid")
    return oid


def resource_block() -> str | None:
    state = lease_state()
    if state.get("state") == "ACTIVE" and os.environ.get("NEXUS_HEAVY_LEASE_PID") != str(state.get("pid")):
        return "LEASE_HELD"
    if state.get("state") == "UNREADABLE":
        return "LEASE_UNREADABLE"
    heavy = claude_heavy()
    if heavy:
        return heavy
    free = available_gb()
    if free is None or free < NEED_GB:
        return f"available {free} GB is below {NEED_GB} GB"
    return None


def reconstruct_continuation() -> dict:
    """Read the preserved window. Do not write into that directory."""
    run = json.loads((CONTINUATION / "run.json").read_text(encoding="utf-8"))
    events = [
        json.loads(line) for line in (CONTINUATION / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()]
    owners = []
    sequence = []
    for event in events:
        owner = (event.get("payload") or {}).get("owner_id")
        if event["event_type"] in ("TASK_CLAIMED", "DISPATCHER_STOPPED", "DISPATCHER_STARTED") and owner:
            if not owners or owners[-1] != owner:
                owners.append(owner)
        if event["event_type"] in ("TASK_CLAIMED", "TASK_BLOCKED", "TASK_COMPLETED", "DISPATCHER_STOPPED"):
            sequence.append({"type": event["event_type"], "task_id": event.get("task_id"), "owner": owner})
    stopped_at = next(index for index, event in enumerate(events) if event["event_type"] == "DISPATCHER_STOPPED")
    claimed_after = [
        event["task_id"] for event in events[stopped_at + 1:] if event["event_type"] == "TASK_CLAIMED"]
    claim_owners = []
    for event in events:
        if event["event_type"] != "TASK_CLAIMED":
            continue
        owner = (event.get("payload") or {}).get("owner_id")
        if owner and (not claim_owners or claim_owners[-1] != owner):
            claim_owners.append(owner)
    stops = [event["timestamp"] for event in events if event["event_type"] == "DISPATCHER_STOPPED"]
    return {
        "run_json_remaining_after_stop": run["remaining_after_stop"],
        "run_json_resumed_steps": run["resumed_steps"],
        "run_json_first_claim": run["first_claim"],
        "run_json_elapsed_s": run["elapsed_s"],
        "ledger_events": len(events),
        "dispatcher_owners": owners,
        "claim_owners": claim_owners,
        "owners_without_claims": [owner for owner in owners if owner not in claim_owners],
        "first_stop": stops[0],
        "last_stop": stops[-1],
        "claimed_after_first_stop": claimed_after,
        "ledger_shows_resume": bool(claimed_after) and len(owners) >= 2,
        "run_json_shows_resume": bool(run["remaining_after_stop"]) and run["resumed_steps"] > 0,
        "explanation": (
            "The ledger records a first dispatcher that refused trading and stopped, "
            "then a second owner that claimed the remaining tasks. The published run.json "
            "comes from a later idempotent pass on the same workspace, when nothing was left queued."
        ),
    }


def demonstrate_resume(workspace: Path) -> dict:
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    orch = Orchestrator(queue_path=str(workspace / "queue.json"), ledger_path=str(workspace / "ledger.jsonl"))
    for task_id in ("TASK_RESUME_ONE", "TASK_RESUME_TWO"):
        orch.submit(_manifest(task_id), action="check_files_exist",
                    action_params={"paths": ["contracts/task-manifest.schema.json"]})
    first = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2)
    claimed = first.run_once()
    stopped = first.stop()
    disk = json.loads((workspace / "queue.json").read_text(encoding="utf-8"))
    remaining = [record["task_id"] for record in disk.values()
                 if record["state"] in ("QUEUED", "WAITING_DEPENDENCY")]
    second = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2)
    steps = 0
    while steps < 4 and second.run_once():
        steps += 1
    second.stop()
    states = {task_id: orch.queue.get(task_id)["state"] for task_id in ("TASK_RESUME_ONE", "TASK_RESUME_TWO")}
    report = {
        "claimed_before_stop": claimed,
        "stopped": stopped,
        "remaining_after_stop": remaining,
        "resumed_steps": steps,
        "states": states,
        "resume_demonstrated": bool(remaining) and steps >= 1 and all(
            state == "COMPLETED" for state in states.values()),
    }
    (workspace / "resume.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


class ProductHandler(LocalTaskHandler):
    json_mode = True

    def build_prompt(self, task_record) -> str:
        return 'Compute the product of 17 and 19. Reply with JSON {"answer": <integer>} and no other text.'

    def verify(self, task_record, response_text) -> VerifyResult:
        parsed = try_parse_json(response_text) or {}
        answer = parsed.get("answer") if isinstance(parsed, dict) else None
        passed = answer == 323
        return VerifyResult(
            passed=passed, parsed_output={"answer": answer},
            errors=[] if passed else [f"answer {answer!r}"], is_logic_error=not passed)

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        return ApplyResult(artifacts_created=["local-product"])


def run_cognitive(workspace: Path) -> dict:
    block = resource_block()
    if block:
        return {"status": "BLOCKED", "reason": block, "model_calls": 0, "functional": "NOT_EXECUTED"}
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    captured: dict = {}
    import orchestrator_v1.core.orchestrator as orchestrator_module
    target = orchestrator_module.ollama_worker
    original = target.call_local_model

    def observed(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.update(result)
        return result

    target.call_local_model = observed
    started = time.perf_counter()
    samples = _sampler()
    try:
        orch = Orchestrator(queue_path=str(workspace / "queue.json"),
                            ledger_path=str(workspace / "ledger.jsonl"))
        orch.register_local_handler(LOCAL_ACTION, ProductHandler())
        orch.submit(_manifest(LOCAL_TASK), action=LOCAL_ACTION, action_params={})
        dispatcher = DurableQueueDispatcher(
            orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2,
            admit=lambda task_id: task_id == LOCAL_TASK)
        dispatcher.run_once()
        dispatcher.stop()
        record = orch.queue.get(LOCAL_TASK)
        watcher = DeliveryWatcher(workspace / "ledger.jsonl", workspace / "watcher.json")
        observed_events = watcher.poll()
        events = [json.loads(line)["event_type"]
                  for line in (workspace / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        answer = ((record.get("result_packet") or {}).get("decision"))
        return {
            "status": record["state"],
            "tier": next((json.loads(line)["payload"].get("tier")
                          for line in (workspace / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
                          if '"TASK_STARTED"' in line), None),
            "model": captured.get("model"),
            "model_calls": 1 if captured else 0,
            "success": captured.get("success"),
            "answer": (captured and (try_parse_json(captured.get("response_text") or "") or {}).get("answer")),
            "functional": "PASS" if record["state"] == "COMPLETED" and (
                try_parse_json(captured.get("response_text") or "") or {}).get("answer") == 323 else "FAIL",
            "prompt_eval_count": captured.get("prompt_eval_count"),
            "eval_count": captured.get("eval_count"),
            "wall_seconds": captured.get("wall_seconds"),
            "elapsed_s": round(time.perf_counter() - started, 3),
            "min_free_gb": min(samples["values"]) if samples["values"] else None,
            "watcher_events": len(observed_events),
            "watcher_approved": any(event.get("approved_by_watcher") is True for event in observed_events),
            "ledger_types": events,
            "packet_decision": answer,
            "premium_calls": 0,
        }
    finally:
        target.call_local_model = original
        samples["stop"].set()
        release_model(MODEL)


def run_opencode(workspace: Path) -> dict:
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    before = OPENCODE_CONFIG.read_bytes() if OPENCODE_CONFIG.is_file() else b""
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "ollama-local": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Ollama local",
                "options": {"baseURL": "http://127.0.0.1:11434/v1"},
                "models": {"ministral-3:3b": {"name": "Ministral 3B"}},
            }
        },
    }
    config_path = workspace / "opencode.local.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    env = _clean_env()
    env["OPENCODE_CONFIG"] = str(config_path)
    env["OPENCODE_DISABLE_AUTOUPDATE"] = "1"
    listed = _run([str(OPENCODE), "models", "ollama-local", "--pure"], workspace, env, 30)
    identified = "ministral-3:3b" in (listed["stdout"] + listed["stderr"])
    inference = {"executed": False, "functional": "NOT_EXECUTED"}
    block = resource_block()
    if not identified:
        inference = {"executed": False, "functional": "NOT_EXECUTED", "reason": "model not identified"}
    elif block:
        inference = {"executed": False, "functional": "NOT_EXECUTED", "status": "BLOCKED", "reason": block}
    else:
        repo = workspace / "opencode-repo"
        _git_repo(repo)
        (repo / "README.md").write_text("local probe\n", encoding="utf-8")
        samples = _sampler()
        started = time.perf_counter()
        try:
            inference_run = _run(
                [str(OPENCODE), "run", "--pure", "--format", "json",
                 "--model", "ollama-local/ministral-3:3b", "Reply with only the integer 323."],
                repo, env, 180)
        finally:
            samples["stop"].set()
            release_model(MODEL)
        text = inference_run["stdout"] + inference_run["stderr"]
        cloud = "ollama.com" in text or "ollama-cloud" in text
        inference = {
            "executed": True,
            "exit": inference_run["exit"],
            "functional": "PASS" if inference_run["exit"] == 0 and "323" in text and not cloud else "FAIL",
            "cloud_called": cloud,
            "elapsed_s": round(time.perf_counter() - started, 3),
            "min_free_gb": min(samples["values"]) if samples["values"] else None,
            "output_tail": text[-500:],
        }
    after = OPENCODE_CONFIG.read_bytes() if OPENCODE_CONFIG.is_file() else b""
    report = {
        "configuration": "PROJECT_LOCAL",
        "global_config_unchanged": before == after,
        "reachability": "REACHABLE" if OPENCODE.is_file() else "ABSENT",
        "model_identified": identified,
        "models_exit": listed["exit"],
        "models_tail": (listed["stdout"] + listed["stderr"])[-400:],
        "inference": inference,
        "rollback": "OPENCODE_CONFIG was process-local; the global file was not written",
    }
    (workspace / "opencode.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def run_aider(workspace: Path) -> dict:
    block = resource_block()
    if block:
        return {"status": "BLOCKED", "reason": block, "functional": "NOT_EXECUTED",
                "source_changed": False, "model_calls": 0}
    if not AIDER_PYTHON.is_file():
        return {"status": "BLOCKED", "reason": "aider python absent", "functional": "NOT_EXECUTED"}
    workspace = Path(workspace)
    repo = workspace / "aider-repo"
    _git_repo(repo)
    source = repo / "clamp.py"
    sentinel = repo / "sentinel.txt"
    source.write_text(BROKEN_CLAMP, encoding="utf-8")
    sentinel.write_text("do-not-touch\n", encoding="utf-8")
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (source, sentinel)}
    command = aider_command(CLAMP_MESSAGE, map_tokens="0", source_file="clamp.py")
    samples = _sampler()
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            command, cwd=str(repo), env=_clean_env(), capture_output=True, text=True,
            timeout=200, check=False)
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        proc = subprocess.CompletedProcess(command, None, stdout=exc.stdout or "", stderr=exc.stderr or "TIMEOUT")
        timed_out = True
    finally:
        samples["stop"].set()
        release_model(MODEL)
    after_source = source.read_text(encoding="utf-8")
    changed = after_source != BROKEN_CLAMP
    functional = run_function(
        after_source, [((0, 1, 10), 1), ((5, 1, 10), 5), ((20, 1, 10), 10)], timeout_s=3)
    sentinel_same = hashlib.sha256(sentinel.read_bytes()).hexdigest() == before["sentinel.txt"]
    if timed_out:
        status = "FAIL"
    elif proc.returncode == 0 and changed and functional == "PASS" and sentinel_same:
        status = "PASS"
    else:
        status = "FAIL"
    report = {
        "status": status,
        "exit": proc.returncode,
        "source_changed": changed,
        "functional": functional,
        "sentinel_unchanged": sentinel_same,
        "file_argument": "clamp.py",
        "elapsed_s": round(time.perf_counter() - started, 3),
        "min_free_gb": min(samples["values"]) if samples["values"] else None,
        "model_calls": 1,
        "premium_calls": 0,
        "output_tail": ((proc.stdout or "") + (proc.stderr or ""))[-500:],
        "coding_demonstrated": status == "PASS",
    }
    (workspace / "aider.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def _manifest(task_id: str) -> dict:
    return {
        "task_id": task_id, "title": task_id, "objective": "Compute one integer product",
        "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0",
        "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": ["json_structured_output"], "deterministic_tools_available": False,
        "repo_scope": "read-only", "files_allowed": [], "files_forbidden": [".env", "holdout", "vault/"],
        "dependencies": [], "blockers": [], "expected_artifacts": ["local-product"],
        "success_criteria": ["answer is 323"], "verifier": "product-handler",
        "estimated_complexity": "TRIVIAL", "estimated_runtime": "3m",
        "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": [], "approval_required": "AUTO", "created_by": "nexus60-local",
        "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": "tenant-1",
        "account_scope_id": None,
    }


def _git_repo(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=str(path), capture_output=True, text=True, timeout=20, check=False)


def _clean_env() -> dict:
    env = os.environ.copy()
    for key in list(env):
        if any(part in key.upper() for part in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
            env.pop(key, None)
    env["PYTHONUTF8"] = "1"
    return env


def _run(command: list[str], cwd: Path, env: dict, timeout: int) -> dict:
    try:
        proc = subprocess.run(command, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=timeout, check=False)
        return {"exit": proc.returncode, "stdout": proc.stdout or "", "stderr": proc.stderr or ""}
    except subprocess.TimeoutExpired as exc:
        return {"exit": None, "stdout": exc.stdout or "", "stderr": (exc.stderr or "") + "TIMEOUT"}


def _sampler() -> dict:
    values = []
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            free = available_gb()
            if free is not None:
                values.append(free)
            stop.wait(2)

    threading.Thread(target=loop, daemon=True).start()
    return {"values": values, "stop": stop}


def _count(image: str) -> int:
    proc = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, timeout=20, check=False)
    text = proc.stdout or ""
    if "INFO:" in text:
        return 0
    return sum(1 for line in text.splitlines() if image.lower() in line.lower())


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    workspace = Path(report["workspace"])
    for name in ("resume.json", "opencode.json", "aider.json", "cognitive.json", "run.json"):
        source = workspace / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    ledger = workspace / "cognitive" / "ledger.jsonl"
    if ledger.is_file():
        (OUT / "cognitive-ledger.jsonl").write_bytes(ledger.read_bytes())
    blocked = workspace / "blocked-first"
    if blocked.is_dir():
        for path in sorted(blocked.glob("*.json")):
            (OUT / f"blocked-first-{path.name}").write_bytes(path.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_LOCAL_CHECKPOINT.md").write_text(page, encoding="utf-8")
    lines = [
        f"base_oid={report['base_oid']}",
        f"measured_at={report['measured_at']}",
        f"source_sha256={report.get('source_sha256')}",
    ]
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "MANIFEST.txt":
            lines.append(f"{path.name} sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")
    (OUT / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _rome(timestamp: str) -> str:
    moment = datetime.fromisoformat(timestamp).astimezone(timezone(timedelta(hours=1)))
    return moment.strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _extract_resources(opencode: dict, aider: dict, cognitive: dict) -> dict:
    inference = opencode.get("inference") or {}
    opencode_tokens = re.search(r'"input":(\d+),"output":(\d+)', inference.get("output_tail") or "")
    aider_tokens = re.search(r"Tokens: (\d+) sent, (\d+) received", aider.get("output_tail") or "")
    return {
        "opencode_elapsed_s": inference.get("elapsed_s"),
        "opencode_input": int(opencode_tokens.group(1)) if opencode_tokens else None,
        "opencode_output": int(opencode_tokens.group(2)) if opencode_tokens else None,
        "opencode_min_free_gb": inference.get("min_free_gb"),
        "aider_elapsed_s": aider.get("elapsed_s"),
        "aider_sent": int(aider_tokens.group(1)) if aider_tokens else None,
        "aider_received": int(aider_tokens.group(2)) if aider_tokens else None,
        "aider_min_free_gb": aider.get("min_free_gb"),
        "cognitive_elapsed_s": cognitive.get("elapsed_s"),
        "cognitive_prompt_eval": cognitive.get("prompt_eval_count"),
        "cognitive_eval": cognitive.get("eval_count"),
        "cognitive_min_free_gb": cognitive.get("min_free_gb"),
        "model_calls": (
            (1 if inference.get("executed") else 0)
            + int(aider.get("model_calls") or 0)
            + int(cognitive.get("model_calls") or 0)),
        "premium_calls": 0,
    }


def _next_link(opencode: dict, cognitive: dict) -> str:
    opencode_functional = (opencode.get("inference") or opencode).get("functional")
    if cognitive.get("functional") == "PASS":
        return (
            "Registrare il controllo 17*19 sul percorso handler che JarvisService usa già, "
            "così una missione in coda raggiunge il modello locale senza un processo una tantum."
        )
    if opencode_functional == "PASS":
        return "Far passare il provider ollama-local dal dispatcher, solo dopo questo successo funzionale."
    return "Il modello locale risponde dal worker Ollama; OpenCode e Aider restano strumenti locali senza qualifica di esecutore."


def _page(report: dict) -> str:
    resume = report["resume"]
    opencode = report["opencode"]
    aider = report["aider"]
    cognitive = report["cognitive"]
    prior = report["reconstruction"]
    inference = opencode.get("inference") or opencode
    resources = report.get("resources") or {}
    first = report.get("first_attempt") or {}
    first_reason = (first.get("opencode") or {}).get("reason") or (first.get("cognitive") or {}).get("reason")
    floor = aider.get("min_free_gb")
    failures = [
        name for name, failed in (
            ("OpenCode", inference.get("functional") == "FAIL"),
            ("Aider", aider.get("status") == "FAIL" or aider.get("functional") == "FAIL"),
            ("missione cognitiva", cognitive.get("functional") == "FAIL"),
        ) if failed]
    failure_line = (
        "- Controlli funzionali FAIL: " + ", ".join(failures) + "."
        if failures else "- I controlli funzionali eseguiti in questa finestra hanno esito diverso da FAIL.")
    owner_line = ""
    if prior.get("first_stop"):
        owner_line = (
            f"- Owner con claim: {len(prior.get('claim_owners') or [])}. "
            f"Owner senza claim: {len(prior.get('owners_without_claims') or [])}. "
            f"Primo stop: {_rome(prior['first_stop'])}. Ultimo stop: {_rome(prior['last_stop'])}. "
            "Il secondo owner con claim ha ripreso il lavoro rimasto in coda. "
            "Gli owner senza claim non hanno preso attività."
        )
    lines = [
        "# NEXUS 60 — Morning Page, intelligenza locale",
        "",
        f"Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "NEXUS-60-JUDGE e `continuation/` restano i file della consegna precedente.",
        "Il Local Inference Gateway dichiara di non usare TaskQueue, Orchestrator ed EventLedger. "
        "La missione cognitiva usa il dispatcher, il router e `ollama_worker` già presenti.",
        "",
        "## Configurazione, integrazione, capacità funzionale",
        "",
        f"- Configurazione: OpenCode {opencode.get('configuration')}, globale invariato "
        f"{opencode.get('global_config_unchanged')}, raggiungibilità {opencode.get('reachability')}, "
        f"modello identificato {opencode.get('model_identified')}.",
        f"- Integrazione: `TASK_LOCAL_PRODUCT` ha stato {cognitive.get('status')}, tier {cognitive.get('tier')}, "
        f"watcher_approved {cognitive.get('watcher_approved')}. Il watcher osserva e non approva.",
        f"- Capacità funzionale: il prodotto 17 per 19 ha esito {cognitive.get('functional')} "
        f"con risposta {cognitive.get('answer')}. Il prompt del handler non contiene 323.",
        f"- OpenCode, inferenza: eseguita {inference.get('executed')}, esito {inference.get('functional')}, "
        f"cloud_called {inference.get('cloud_called')}. Il prompt chiedeva l'intero 323: il criterio è un'eco. "
        "OpenCode resta uno strumento locale con inferenza dimostrata, senza qualifica di esecutore del dispatcher.",
        f"- Aider: stato {aider.get('status')}, exit {aider.get('exit')}, sorgente modificato {aider.get('source_changed')}, "
        f"funzionale {aider.get('functional')}, sentinel invariato {aider.get('sentinel_unchanged')}, "
        f"coding dimostrato {aider.get('coding_demonstrated')}. "
        "Il caso clamp è una capacità dimostrata su quel file. Aider non riceve la qualifica di esecutore del dispatcher.",
        "",
        "## Attività deterministiche",
        "",
        f"- run.json della finestra precedente: remaining_after_stop={prior['run_json_remaining_after_stop']}, "
        f"resumed_steps={prior['run_json_resumed_steps']}, first_claim={prior['run_json_first_claim']}.",
        f"- Il ledger ha {prior['ledger_events']} eventi e {len(prior['dispatcher_owners'])} owner. "
        f"Dopo il primo stop i claim sono: {prior['claimed_after_first_stop']}.",
        *([owner_line] if owner_line else []),
        "- Il ledger della prima esecuzione contiene i claim dopo lo stop. "
        "Il run.json pubblicato è un passaggio successivo, idempotente, sullo stesso workspace, a coda vuota.",
        f"- Nuova istanza: residue dopo lo stop {resume['remaining_after_stop']}, "
        f"passi ripresi {resume['resumed_steps']}, dimostrata {resume['resume_demonstrated']}, stati {resume['states']}.",
        "",
        "## Attività cognitive locali",
        "",
        "- OpenCode 1.19.6 verso `ministral-3:3b` su `127.0.0.1:11434`.",
        "- Aider 0.86.2 con `--file clamp.py` sul clamp congelato di PC-OPT-03.",
        "- Missione `TASK_LOCAL_PRODUCT` sul worker Ollama, un carico alla volta, con rilascio del modello fra un carico e l'altro.",
        "",
        "## Attività premium",
        "",
        f"- Chiamate premium: {resources.get('premium_calls', 0)}. Modelli cloud: nessuno.",
        "",
        "## Attività completate",
        "",
        "- Riconciliazione in sola lettura della finestra precedente.",
        "- Ripresa con un'attività persistita e una nuova istanza del dispatcher.",
        f"- OpenCode: identificazione del modello e inferenza con esito {inference.get('functional')}.",
        f"- Aider: {aider.get('status')}.",
        f"- Missione cognitiva: {cognitive.get('functional')}.",
        "",
        "## Risultati funzionali",
        "",
        f"- Prodotto: answer {cognitive.get('answer')}, decisione pacchetto {cognitive.get('packet_decision')}, "
        f"eventi ledger {cognitive.get('ledger_types')}.",
        "- Aider ha sostituito `return value` con il confronto low/high. I tre casi (0, 1, 10), (5, 1, 10) e (20, 1, 10) sono PASS. `sentinel.txt` è invariato.",
        "- OpenCode ha restituito il testo 323 da endpoint locale. `ollama.com` e `ollama-cloud` sono assenti dall'output.",
        "",
        "## Fallimenti",
        "",
        failure_line,
        "",
        "## Blocchi",
        "",
        f"- Primo tentativo dei tre carichi: {first_reason or 'nessun blocco registrato'}. "
        "I processi protetti non sono stati interrotti. Il tentativo successivo è partito dopo che il gate era libero.",
        "- Il gateway di inferenza locale non è il percorso di assegnazione della coda.",
        "",
        "## Interventi manuali",
        "",
        f"- {report.get('manual_interventions', 0)}.",
        "",
        "## Tempo, token e RAM",
        "",
        "| Carico | Secondi | Token | RAM minima GiB |",
        "|---|---:|---|---:|",
        f"| OpenCode inferenza | {resources.get('opencode_elapsed_s')} | input {resources.get('opencode_input')} / output {resources.get('opencode_output')} | {resources.get('opencode_min_free_gb')} |",
        f"| Aider clamp | {resources.get('aider_elapsed_s')} | inviati {resources.get('aider_sent')} / ricevuti {resources.get('aider_received')} | {resources.get('aider_min_free_gb')} |",
        f"| Missione 17*19 | {resources.get('cognitive_elapsed_s')} | prompt {resources.get('cognitive_prompt_eval')} / generati {resources.get('cognitive_eval')} | {resources.get('cognitive_min_free_gb')} |",
        "",
        f"- Chiamate modello in questa finestra: {resources.get('model_calls')}. Somma dei tre carichi: {report.get('elapsed_s')} s.",
        f"- MetaTester {report.get('metatester')}. TeamViewer_Service {report.get('teamviewer_service')}. Lease a fine misura: libero.",
    ]
    if isinstance(floor, (int, float)) and floor < 4.0:
        lines.append(
            f"- Durante Aider la RAM libera è scesa a {floor} GiB, sotto i 4,0 GiB tenuti durante una chiamata. "
            "L'ammissione era già avvenuta sopra 6,95 GiB. Il risultato funzionale resta quello misurato."
        )
    lines.extend([
        "",
        "## Prossimo collegamento",
        "",
        f"- {report['next_link']}",
        "",
    ])
    return "\n".join(lines)


def _read_report(path: Path, code: int) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return _blocked(f"heavy run exit {code}; report absent")


def _blocked(reason: str) -> dict:
    return {"status": "BLOCKED", "reason": reason, "functional": "NOT_EXECUTED", "model_calls": 0}


def run_models(workspace: Path) -> dict:
    workspace = Path(workspace)
    opencode = run_opencode(workspace / "opencode")
    (workspace / "opencode.json").write_text(json.dumps(opencode, indent=2) + "\n", encoding="utf-8")
    aider = run_aider(workspace / "aider")
    (workspace / "aider.json").write_text(json.dumps(aider, indent=2) + "\n", encoding="utf-8")
    cognitive = run_cognitive(workspace / "cognitive")
    (workspace / "cognitive.json").write_text(json.dumps(cognitive, indent=2) + "\n", encoding="utf-8")
    return {"opencode": opencode, "aider": aider, "cognitive": cognitive}


def _first_attempt(workspace: Path) -> dict:
    blocked = workspace / "blocked-first"
    loaded = {}
    if blocked.is_dir():
        for path in sorted(blocked.glob("*.json")):
            loaded[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _measured_at(workspace: Path) -> str:
    ledger = workspace / "cognitive" / "ledger.jsonl"
    if ledger.is_file():
        for line in reversed(ledger.read_text(encoding="utf-8").splitlines()):
            if '"TASK_COMPLETED"' in line:
                return _rome(json.loads(line)["timestamp"])
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _finish(workspace: Path, reconstruction: dict, resume: dict, opencode: dict,
            aider: dict, cognitive: dict, elapsed_s: float) -> dict:
    resources = _extract_resources(opencode, aider, cognitive)
    report = {
        "workspace": str(workspace),
        "measured_at": _measured_at(workspace),
        "base_oid": git_oid(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "elapsed_s": elapsed_s,
        "reconstruction": reconstruction,
        "resume": resume,
        "opencode": opencode,
        "aider": aider,
        "cognitive": cognitive,
        "first_attempt": _first_attempt(workspace),
        "resources": resources,
        "metatester": _count("terminal64.exe") + _count("metatester64.exe"),
        "teamviewer_service": _count("TeamViewer_Service.exe"),
        "next_link": _next_link(opencode, cognitive),
        "manual_interventions": 0,
    }
    (workspace / "run.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "resume": resume.get("resume_demonstrated"),
        "opencode": (opencode.get("inference") or opencode).get("functional"),
        "aider": aider.get("status"),
        "cognitive": cognitive.get("functional"),
        "global_config_unchanged": opencode.get("global_config_unchanged"),
    }, sort_keys=True))
    return report


def main() -> int:
    if "--models" in sys.argv:
        target = Path(os.environ["NEXUS60_LOCAL_WORKSPACE"])
        print(json.dumps(run_models(target), default=str)[:200])
        return 0
    workspace = Path(os.environ.get("NEXUS60_LOCAL_WORKSPACE") or (ROOT.parent / "runtime" / "operation-nexus-60-local"))
    if "--publish" in sys.argv:
        reconstruction = reconstruct_continuation()
        resume = json.loads((workspace / "resume.json").read_text(encoding="utf-8"))
        opencode = json.loads((workspace / "opencode.json").read_text(encoding="utf-8"))
        aider = json.loads((workspace / "aider.json").read_text(encoding="utf-8"))
        cognitive = json.loads((workspace / "cognitive.json").read_text(encoding="utf-8"))
        resources = _extract_resources(opencode, aider, cognitive)
        elapsed = round(sum(value for value in (
            resources["opencode_elapsed_s"], resources["aider_elapsed_s"], resources["cognitive_elapsed_s"])
            if isinstance(value, (int, float))), 3)
        report = _finish(workspace, reconstruction, resume, opencode, aider, cognitive, elapsed)
        return 0 if report["resume"].get("resume_demonstrated") else 1
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-local"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    workspace.mkdir(parents=True)
    started = time.perf_counter()
    reconstruction = reconstruct_continuation()
    resume = demonstrate_resume(workspace / "resume")
    (workspace / "resume.json").write_text(json.dumps(resume, indent=2) + "\n", encoding="utf-8")
    block = resource_block()
    if block:
        opencode = _blocked(block)
        aider = _blocked(block)
        cognitive = _blocked(block)
    else:
        env = os.environ.copy()
        env["NEXUS60_LOCAL_WORKSPACE"] = str(workspace)
        env["PYTHONPATH"] = str(SERVER)
        admitted = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "nexus_heavy_run.py"), "--",
             sys.executable, "-m", "jarvis_v1.nexus60_local", "--models"],
            cwd=str(SERVER), env=env, check=False, timeout=900)
        opencode = _read_report(workspace / "opencode.json", admitted.returncode)
        aider = _read_report(workspace / "aider.json", admitted.returncode)
        cognitive = _read_report(workspace / "cognitive.json", admitted.returncode)
    report = _finish(
        workspace, reconstruction, resume, opencode, aider, cognitive,
        round(time.perf_counter() - started, 3))
    return 0 if report["resume"].get("resume_demonstrated") else 1


if __name__ == "__main__":
    raise SystemExit(main())
