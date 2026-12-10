"""JarvisService local execution window. Previous evidence directories are not written."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.cognitive_window import FLOOR_AFTER_LOAD_GB, available_gb, claude_heavy
from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.local_cognitive import (
    ACTION, CASES, CLASSIFICATION, resource_behavior,
)
from jarvis_v1.ministral_task_compiler import decode_bounded_output
from jarvis_v1.nexus60_local import _count, _sampler, git_oid, reconstruct_continuation, resource_block
from jarvis_v1.service import JarvisService
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.ollama_worker import release_model

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
PRESERVED = DOCS / "local-intelligence"
OUT = DOCS / "jarvis-local"
ATTEMPT = "JARVIS-LOCAL-01"
MODEL = "ministral-3:3b"


def _message(text, conversation_id):
    return {
        "message_id": f"msg_{time.time_ns()}", "user_id": "owner", "channel": "LOCAL",
        "conversation_id": conversation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": text, "attachments": [], "reply_to": None,
        "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _service(workspace: Path) -> JarvisService:
    workspace.mkdir(parents=True, exist_ok=True)
    return JarvisService(
        queue_path=workspace / "queue.json", ledger_path=workspace / "ledger.jsonl",
        conversation_path=workspace / "conversation.json")


def demonstrate_yield(workspace: Path) -> dict:
    service = _service(workspace)
    response = service.handle(_message(CASES["product_17_19"]["phrase"], "yield"))
    dispatcher = DurableQueueDispatcher(
        service.orchestrator, poll_seconds=0.05, lease_seconds=30,
        shutdown_timeout_seconds=1, yield_predicate=lambda: True)
    claimed = dispatcher.run_once()
    dispatcher.stop()
    return {"claimed": claimed, "state": service.queue.get(response["task_id"])["state"],
            "attempt": ATTEMPT}


def demonstrate_crash(workspace: Path) -> dict:
    service = _service(workspace)
    response = service.handle(_message(CASES["bottles"]["phrase"], "crash"))
    task_id = response["task_id"]
    service.queue.transition(task_id, "RUNNING")
    before = Path(service.ledger.path).read_text(encoding="utf-8")
    recovery = DurableQueueDispatcher(
        service.orchestrator, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=1)
    recovery.start()
    stopped = recovery.stop()
    after = Path(service.ledger.path).read_text(encoding="utf-8")
    return {
        "attempt": ATTEMPT, "task_id": task_id,
        "crashed_state": service.queue.get(task_id)["state"],
        "crash_wrote_stop": "DISPATCHER_STOPPED" in before,
        "controlled_stop": bool(stopped) and after.count("DISPATCHER_STOPPED") == 1,
        "recovery_class": (service.queue.get(task_id).get("recovery") or {}).get("classification"),
    }


def demonstrate_classification(workspace: Path) -> dict:
    service = _service(workspace)
    response = service.handle(_message(CLASSIFICATION["phrase"], "classify"))
    ledger = Path(service.ledger.path).read_text(encoding="utf-8")
    return {
        "attempt": ATTEMPT, "category": "classification", "model_calls": 0,
        "expected_class": CLASSIFICATION["expected_class"],
        "recorded_class": "FOLLOW_UP" if '"request_class": "FOLLOW_UP"' in ledger else None,
        "task_created": response.get("task_id") is not None,
        "functional": "PASS" if (
            response.get("task_id") is None and '"request_class": "FOLLOW_UP"' in ledger) else "FAIL",
    }


def _preserved(name: str) -> dict:
    path = PRESERVED / name
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "payload": payload}


def coding_tools() -> dict:
    aider = _preserved("aider.json")
    opencode = _preserved("opencode.json")
    return {
        "attempt": ATTEMPT,
        "aider": {
            "preserved_sha256": aider["sha256"],
            "preserved_status": aider["payload"].get("status"),
            "source_changed": aider["payload"].get("source_changed"),
            "registered_on_jarvis": False,
            "used_through_dispatcher": False,
            "operational_executor": False,
            "minimum_path": (
                "A LocalTaskHandler on the JarvisService orchestrator can call the existing "
                "aider_command. That handler is not registered, so this attempt does not use Aider."),
        },
        "opencode": {
            "preserved_sha256": opencode["sha256"],
            "inference": (opencode["payload"].get("inference") or {}).get("functional"),
            "echo_case": True,
            "coding_demonstrated": False,
            "operational_executor": False,
        },
    }


def _floor_yield() -> bool:
    heavy = claude_heavy()
    free = available_gb()
    return bool(heavy) or free is None or free < FLOOR_AFTER_LOAD_GB


def _run_case(service: JarvisService, dispatcher: DurableQueueDispatcher, case_id: str,
              captured: list) -> dict:
    case = CASES[case_id]
    block = resource_block()
    if block or _floor_yield():
        return {"attempt": ATTEMPT, "case_id": case_id, "category": case["category"],
                "status": "BLOCKED", "functional": "NOT_EXECUTED", "model_calls": 0,
                "reason": block or "available memory is below 4 GiB"}
    before = len(captured)
    samples = _sampler()
    started = time.perf_counter()
    try:
        response = service.handle(_message(case["phrase"], "jarvis-local"))
        task_id = response["task_id"]
        dispatcher.run_once()
    finally:
        samples["stop"].set()
        release_model(MODEL)
    record = service.queue.get(task_id)
    packet = record.get("result_packet") or {}
    visible = decode_bounded_output(packet.get("artifacts_created")) or {}
    calls = captured[before:]
    expect = case["expect"]
    matched = all(visible.get(key) == value for key, value in expect.items())
    functional = "PASS" if record["state"] == "COMPLETED" and matched else (
        "SUSPENDED" if record["state"] == "QUEUED" else "FAIL")
    minimum = min(samples["values"]) if samples["values"] else None
    return {
        "attempt": ATTEMPT, "case_id": case_id, "category": case["category"],
        "task_id": task_id, "status": record["state"], "functional": functional,
        "visible": visible, "decision": packet.get("decision"),
        "model_calls": len(calls),
        "prompt_eval_count": sum(call.get("prompt_eval_count") or 0 for call in calls),
        "eval_count": sum(call.get("eval_count") or 0 for call in calls),
        "elapsed_s": round(time.perf_counter() - started, 3),
        "min_free_gb": minimum,
        "violation": (
            f"available during call {minimum} GiB is below {FLOOR_AFTER_LOAD_GB} GiB"
            if isinstance(minimum, (int, float)) and minimum < FLOOR_AFTER_LOAD_GB else None),
        "premium_calls": 0,
    }


def run_models(workspace: Path) -> dict:
    workspace = Path(workspace)
    service = _service(workspace / "models")
    import orchestrator_v1.core.orchestrator as orchestrator_module
    target = orchestrator_module.ollama_worker
    original = target.call_local_model
    captured = []

    def observed(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.append(result)
        return result

    target.call_local_model = observed
    dispatcher = DurableQueueDispatcher(
        service.orchestrator, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2,
        yield_predicate=_floor_yield, admit=lambda task_id: service.queue.get(task_id).get("action") == ACTION)
    reports = []
    suspended = None
    try:
        for case_id in ("product_17_19", "destination", "bottles"):
            if suspended:
                reports.append({"attempt": ATTEMPT, "case_id": case_id,
                                "category": CASES[case_id]["category"], "status": "BLOCKED",
                                "functional": "NOT_EXECUTED", "model_calls": 0, "reason": suspended})
                continue
            report = _run_case(service, dispatcher, case_id, captured)
            reports.append(report)
            if report.get("violation") or report.get("status") == "BLOCKED":
                suspended = report.get("violation") or report.get("reason")
    finally:
        target.call_local_model = original
        dispatcher.stop()
        release_model(MODEL)
    stopped = "DISPATCHER_STOPPED" in Path(service.ledger.path).read_text(encoding="utf-8")
    reader = JarvisService(
        queue_path=workspace / "models" / "queue.json",
        ledger_path=workspace / "models" / "ledger.jsonl",
        conversation_path=workspace / "models" / "reader-conversation.json")
    consulted = []
    for report in reports:
        task_id = report.get("task_id")
        if not task_id:
            continue
        viewed = reader.handle(_message(f"Fammi vedere {task_id}", "reader"))
        consulted.append({"task_id": task_id, "attempt": ATTEMPT,
                          "summary": viewed.get("summary"), "status": viewed.get("status")})
    watcher = DeliveryWatcher(workspace / "models" / "ledger.jsonl", workspace / "models" / "watcher.json")
    observed = watcher.poll()
    payload = {
        "attempt": ATTEMPT, "cases": reports, "consulted_by_new_instance": consulted,
        "controlled_stop": stopped, "model_calls": sum(item.get("model_calls") or 0 for item in reports),
        "premium_calls": 0,
        "watcher_approved": any(event.get("approved_by_watcher") is True for event in observed),
    }
    (workspace / "models.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def _rome(moment: datetime | None = None) -> str:
    value = moment or datetime.now(timezone(timedelta(hours=1)))
    return value.strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _page(report: dict) -> str:
    models = report["models"]
    cases = {item["case_id"]: item for item in models.get("cases") or []}
    product = cases.get("product_17_19") or {}
    return "\n".join([
        "# NEXUS 60 — Morning Page, esecuzione locale di Jarvis",
        "",
        f"Tentativo: {ATTEMPT}. Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "NEXUS-60-JUDGE, `continuation/` e `local-intelligence/` restano i file delle consegne precedenti.",
        "",
        "## Integrazione",
        "",
        "- JarvisService registra `local_cognitive` sul proprio orchestratore.",
        "- Una frase del percorso conversazionale crea la missione in coda. `handle` non chiama il modello.",
        f"- Il dispatcher esistente esegue la missione. Stato della regressione 17×19: {product.get('status')}.",
        f"- Una nuova istanza legge il risultato. Arresto controllato: {models.get('controlled_stop')}.",
        f"- Watcher approved: {models.get('watcher_approved')}.",
        "",
        "## Capacità funzionale",
        "",
        f"- Regressione 17×19: {product.get('functional')}. Risposta visibile: {product.get('visible')}.",
        f"- Estrazione: {(cases.get('destination') or {}).get('functional')}.",
        f"- Calcolo nuovo: {(cases.get('bottles') or {}).get('functional')}.",
        f"- Classificazione deterministica: {report['classification']['functional']}, "
        f"classe {report['classification']['recorded_class']}, chiamate modello 0.",
        "- OpenCode resta inferenza locale a eco. Aider resta il caso clamp già misurato e non è un esecutore del dispatcher.",
        "",
        "## Conformità delle risorse",
        "",
        f"- Ammissione cognitiva: {report['resources']['admission_gb']} GiB. "
        f"Pavimento durante la chiamata: {report['resources']['floor_after_load_gb']} GiB.",
        "- `call_local_model` controlla il lease e non interrompe la richiesta in corso.",
        "- Un nuovo carico si sospende se `yield_predicate` segnala meno di 4 GiB.",
        "- `dispatcher.stop` scrive `DISPATCHER_STOPPED`. Un task rimasto RUNNING dopo un crash diventa BLOCKED alla nuova istanza, senza replay.",
        f"- Violazioni in questo tentativo: {[item.get('violation') for item in models.get('cases') or [] if item.get('violation')] or 'nessuna'}.",
        "",
        "| Caso | Secondi | Token prompt | Token generati | RAM minima GiB | Chiamate |",
        "|---|---:|---:|---:|---:|---:|",
        *[
            f"| {item.get('case_id')} | {item.get('elapsed_s')} | {item.get('prompt_eval_count')} | "
            f"{item.get('eval_count')} | {item.get('min_free_gb')} | {item.get('model_calls')} |"
            for item in models.get("cases") or []
        ],
        "",
        f"- Chiamate modello del tentativo {ATTEMPT}: {models.get('model_calls')}. "
        f"MetaTester {report.get('metatester')}. TeamViewer_Service {report.get('teamviewer_service')}.",
        "",
        "## Limiti residui",
        "",
        "- Il dispatcher di questa finestra è stato avviato e fermato. Nessun servizio permanente.",
        "- Aider non è passato dal dispatcher, quindi non è un esecutore operativo.",
        "- OpenCode non è un esecutore di coding.",
        f"- Chiamate premium: {models.get('premium_calls', 0)}. Interventi manuali: 0.",
        "",
        "## Continuità",
        "",
        f"- F-RL-19 resta: remaining_after_stop={report['frl19']['run_json_remaining_after_stop']}, "
        f"resumed_steps={report['frl19']['run_json_resumed_steps']}.",
        f"- Crash simulato: stato {report['crash']['crashed_state']}, "
        f"lo stop del processo interrotto è assente ({report['crash']['crash_wrote_stop']}), "
        f"lo stop dell'istanza di recupero è {report['crash']['controlled_stop']}.",
        "",
        "## Prossimo collegamento",
        "",
        f"- {report['next_link']}",
        "",
    ])


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    workspace = Path(report["workspace"])
    for name in ("classification.json", "crash.json", "coding_tools.json", "models.json", "run.json"):
        source = workspace / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    ledger = workspace / "models" / "ledger.jsonl"
    if ledger.is_file():
        (OUT / "models-ledger.jsonl").write_bytes(ledger.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_JARVIS_CHECKPOINT.md").write_text(page, encoding="utf-8")
    lines = [f"attempt={ATTEMPT}", f"base_oid={report['base_oid']}", f"measured_at={report['measured_at']}",
             f"source_sha256={report['source_sha256']}"]
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "MANIFEST.txt":
            lines.append(f"{path.name} sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")
    (OUT / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _blocked_models(reason: str) -> dict:
    return {
        "attempt": ATTEMPT, "controlled_stop": False, "model_calls": 0, "premium_calls": 0,
        "watcher_approved": False, "consulted_by_new_instance": [],
        "cases": [
            {"attempt": ATTEMPT, "case_id": case_id, "category": CASES[case_id]["category"],
             "status": "BLOCKED", "functional": "NOT_EXECUTED", "model_calls": 0, "reason": reason}
            for case_id in ("product_17_19", "destination", "bottles")],
    }


def _finish(workspace: Path, classification: dict, crash: dict, tools: dict, models: dict,
           measured_at: str | None = None) -> dict:
    product = next((item for item in models.get("cases") or [] if item.get("case_id") == "product_17_19"), {})
    if product.get("functional") == "PASS":
        next_link = (
            "Far leggere a JarvisService il risultato verificato nella stessa conversazione "
            "che ha creato la missione, senza una seconda conversazione di lettura.")
    else:
        next_link = "Ripetere la regressione 17×19 quando il gate di 6,95 GiB è libero."
    report = {
        "workspace": str(workspace), "attempt": ATTEMPT, "measured_at": measured_at or _rome(),
        "base_oid": git_oid(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "classification": classification, "crash": crash, "coding_tools": tools,
        "models": models, "resources": resource_behavior(),
        "frl19": reconstruct_continuation(),
        "metatester": _count("terminal64.exe") + _count("metatester64.exe"),
        "teamviewer_service": _count("TeamViewer_Service.exe"),
        "next_link": next_link, "manual_interventions": 0,
    }
    (workspace / "run.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "attempt": ATTEMPT,
        "classification": classification.get("functional"),
        "product": product.get("functional"),
        "model_calls": models.get("model_calls"),
    }, sort_keys=True))
    return report


def main() -> int:
    if "--publish" in sys.argv:
        workspace = Path(os.environ["NEXUS60_JARVIS_WORKSPACE"])
        previous = json.loads((workspace / "run.json").read_text(encoding="utf-8"))
        _finish(
            workspace,
            json.loads((workspace / "classification.json").read_text(encoding="utf-8")),
            json.loads((workspace / "crash.json").read_text(encoding="utf-8")),
            json.loads((workspace / "coding_tools.json").read_text(encoding="utf-8")),
            json.loads((workspace / "models.json").read_text(encoding="utf-8")),
            measured_at=previous.get("measured_at"))
        return 0
    if "--models" in sys.argv:
        run_models(Path(os.environ["NEXUS60_JARVIS_WORKSPACE"]))
        return 0
    workspace = Path(os.environ.get("NEXUS60_JARVIS_WORKSPACE")
                     or (ROOT.parent / "runtime" / "operation-nexus-60-jarvis"))
    if workspace.exists():
        import shutil
        shutil.rmtree(workspace, ignore_errors=True)
    workspace.mkdir(parents=True)
    classification = demonstrate_classification(workspace / "classification")
    (workspace / "classification.json").write_text(json.dumps(classification, indent=2) + "\n", encoding="utf-8")
    crash = demonstrate_crash(workspace / "crash")
    (workspace / "crash.json").write_text(json.dumps(crash, indent=2) + "\n", encoding="utf-8")
    tools = coding_tools()
    (workspace / "coding_tools.json").write_text(json.dumps(tools, indent=2) + "\n", encoding="utf-8")
    block = resource_block()
    if block:
        models = _blocked_models(block)
        (workspace / "models.json").write_text(json.dumps(models, indent=2) + "\n", encoding="utf-8")
    else:
        env = os.environ.copy()
        env["NEXUS60_JARVIS_WORKSPACE"] = str(workspace)
        env["PYTHONPATH"] = str(SERVER)
        subprocess.run(
            [sys.executable, str(ROOT / "tools" / "nexus_heavy_run.py"), "--",
             sys.executable, "-m", "jarvis_v1.nexus60_jarvis", "--models"],
            cwd=str(SERVER), env=env, check=False, timeout=900)
        path = workspace / "models.json"
        models = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else _blocked_models(
            "heavy run finished without a report")
    _finish(workspace, classification, crash, tools, models)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
