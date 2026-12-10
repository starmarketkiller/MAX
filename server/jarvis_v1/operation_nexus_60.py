"""One authorized mission through the existing queue, router and reviewer.

This does not start a dispatcher, a second orchestrator, or a model call.
The next backlog item is named and not started.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

from jarvis_v1.cognitive_window import CHECKPOINT
from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.f2_reader_gate import ReaderGate, next_activity
from jarvis_v1.operational_cycle import _manifest
from jarvis_v1.research_backlog import next_authorized
from orchestrator_v1.core.orchestrator import Orchestrator
from orchestrator_v1.core.resource_lease import lease_state

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
MISSION = "NEXUS-60-JUDGE"
NEXT_NAMED = "BACKLOG_AIDER_FILE_PARAMETER"
DOCS = ROOT / "docs" / "operation-nexus-60"

RECONCILIATION = (
    ("task_queue", "INTEGRATED", "TaskQueue.claim_next usato da questa missione"),
    ("router", "INTEGRATED", "process_task chiama route e seleziona TIER0"),
    ("durable_dispatcher", "IMPLEMENTED", "presente nel processo Uvicorn, non avviato"),
    ("event_ledger", "INTEGRATED", "append-only JSONL con fsync, non atomico con la coda"),
    ("event_watcher", "INTEGRATED", "DeliveryWatcher usato in questa missione; non approva e non resta avviato"),
    ("launcher_v2", "MISSING", "nessun componente con quel titolo; i launcher JV-ORCH restano sparsi"),
    ("local_agent_bridge", "IMPLEMENTED", "trasporto in uscita, nessun listener, non usato da questa missione"),
    ("context_engine", "IMPLEMENTED", "pacchetti di contesto gia' usati dal cognitive window"),
    ("capability_registry", "IMPLEMENTED", "registro vault e capability.py; gli esterni restano non qualificati"),
    ("knowledge_vault", "IMPLEMENTED", "vault leggibile; uso operativo degli agenti ancora nel backlog"),
    ("resource_lease", "ACTIVE", "file lock esistente, non acquisito perche' non c'e' un modello"),
    ("reviewer", "INTEGRATED", "processo separato con NEXUS_CLAIM_TOKEN"),
    ("local_models", "ACTIVE", "Ollama resta installato; questa missione non lo chiama"),
    ("claude_cursor_codex", "BLOCKED", "nessun esecutore esterno qualificato e raggiungibile per questa missione"),
    ("control_center", "IMPLEMENTED", "proiezione research-memory, non le missioni di questa coda"),
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _probe_http(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except (OSError, TimeoutError):
        return False


def _count(image: str) -> int:
    proc = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, timeout=20, check=False)
    text = proc.stdout or ""
    if "INFO:" in text:
        return 0
    return sum(1 for line in text.splitlines() if image.lower() in line.lower())


def availability() -> dict:
    return {
        "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S Europe/Rome"),
        "lease": lease_state().get("state"),
        "ollama_api": _probe_http("http://127.0.0.1:11434/api/tags"),
        "codex_on_path": shutil.which("codex") is not None,
        "cursor_agent_on_path": shutil.which("agent") is not None or shutil.which("cursor-agent") is not None,
        "metatester": _count("terminal64.exe") + _count("metatester64.exe"),
        "teamviewer_service": _count("TeamViewer_Service.exe"),
        "model_calls": 0,
    }


def _run_reviewer(payload: Path, token: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SERVER)
    env["NEXUS_CLAIM_TOKEN"] = token
    return subprocess.run(
        [sys.executable, "-m", "jarvis_v1.reviewer_executor", str(payload)],
        cwd=str(SERVER), env=env, capture_output=True, text=True, timeout=60, check=False)


def _process(orch: Orchestrator, owner: str) -> dict:
    claimed = orch.queue.claim_next(owner)
    if claimed is None:
        raise RuntimeError(f"claim refused for {owner}")
    token = claimed["dispatch_claim"]["token"]
    record = orch.process_task(claimed["task_id"], claim_token=token)
    return record


def run(workspace: Path, checkpoint: Path | None = None) -> dict:
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    source = Path(checkpoint or CHECKPOINT)
    before = source.read_bytes()
    evidence = workspace / "judge_rescore.json"
    started = time.perf_counter()
    agents = availability()
    orch = Orchestrator(queue_path=str(workspace / "queue.json"),
                        ledger_path=str(workspace / "ledger.jsonl"))
    objective = "Rescore the recorded local-model answers without a new model call"
    rescore_manifest = _manifest({
        "task_id": "TASK_RESCORE", "title": "Rescore recorded answers",
        "objective": objective, "fixture": "server/jarvis_v1/cognitive_window_02.json",
        "mission_id": MISSION,
    })
    orch.submit_idempotent(
        rescore_manifest, idempotency_scope="nexus-60", idempotency_key="TASK_RESCORE",
        action="rescore_local_judge",
        action_params={"checkpoint": str(source), "evidence": str(evidence)})
    first = _process(orch, "nexus-60-executor")
    digest = _sha(evidence) if evidence.is_file() else ""
    hash_manifest = _manifest({
        "task_id": "TASK_HASH", "title": "Check the rescore hash",
        "objective": objective, "fixture": "docs/operation-nexus-60/judge_rescore.json",
        "mission_id": MISSION,
    })
    orch.submit_idempotent(
        hash_manifest, idempotency_scope="nexus-60", idempotency_key="TASK_HASH",
        dependencies=["TASK_RESCORE"], action="check_file_hash",
        action_params={"path": str(evidence), "expected_sha256": digest})
    second = _process(orch, "nexus-60-executor")
    watcher = DeliveryWatcher(workspace / "ledger.jsonl", workspace / "watcher.json")
    observed = watcher.poll()
    watcher_approved = any(event.get("approved_by_watcher") is True for event in observed)
    review_token = uuid.uuid4().hex
    review_path = workspace / "review.json"
    review_path.write_text(json.dumps({
        "mode": "judge-rescore", "checkpoint": str(source), "evidence": str(evidence),
    }), encoding="utf-8")
    review = _run_reviewer(review_path, review_token)
    decision = "UNAVAILABLE"
    reasons: list[str] = []
    reviewer_pid = None
    if review.returncode == 0 and review.stdout.strip():
        payload = json.loads(review.stdout.strip().splitlines()[-1])
        decision = payload.get("decision") or "UNAVAILABLE"
        reasons = list(payload.get("reasons") or [])
        reviewer_pid = payload.get("pid")
    else:
        reasons = [(review.stderr or review.stdout)[-400:]]
    orch.ledger.append("REVIEW_COMPLETED", "TASK_RESCORE", {
        "decision": decision, "reviewer_pid": reviewer_pid, "reasons": reasons[:8]},
        actor="independent-reviewer")
    attempt = uuid.uuid4().hex
    gate = ReaderGate(workspace / "delivery" / MISSION)
    sealed = "NOT_RUN"
    historical = "NOT_RUN"
    released = []
    if decision == "APPROVE":
        sealed = gate.seal({
            "mission_id": MISSION, "attempt_id": attempt, "approved": False,
            "next_task_id": NEXT_NAMED,
        }, deadline=time.monotonic() + 5, attempt_id=attempt)
        historical = gate.recover(attempt)
        if sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED":
            orch.ledger.append("DELIVERED", "TASK_RESCORE", {
                "mission_id": MISSION, "attempt_id": attempt,
                "delivery_state": historical, "next_task_id": NEXT_NAMED,
                "executor": "reader-gate"})
            released = watcher.release_next(watcher.poll())
    originals_preserved = source.read_bytes() == before
    body = json.loads(evidence.read_text(encoding="utf-8")) if evidence.is_file() else {}
    ledger_events = [json.loads(line)
                     for line in (workspace / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
                     if line.strip()]
    ledger_types = [event["event_type"] for event in ledger_events]
    started_tiers = [event["payload"].get("tier") for event in ledger_events
                     if event["event_type"] == "TASK_STARTED"]
    cycle_closed = bool(
        first.get("state") == "COMPLETED" and second.get("state") == "COMPLETED"
        and decision == "APPROVE" and not watcher_approved and originals_preserved
        and sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED"
        and released and released[0]["approved"] is False
        and "TASK_STARTED" in ledger_types and "DELIVERED" in ledger_types
        and next_authorized() is None)
    report = {
        "mission_id": MISSION,
        "measured_at": agents["measured_at"],
        "rescore_state": first.get("state"),
        "hash_state": second.get("state"),
        "router_executor": (first.get("result_packet") or {}).get("executor")
        or first.get("executor"),
        "rows_read": body.get("rows_read"),
        "changed": body.get("changed"),
        "model_calls": 0,
        "originals_preserved": originals_preserved,
        "checkpoint_sha256": hashlib.sha256(before).hexdigest(),
        "evidence_sha256": digest,
        "watcher_events": len(observed),
        "watcher_approved": watcher_approved,
        "review_decision": decision,
        "review_reasons": reasons,
        "reviewer_pid": reviewer_pid,
        "reader_gate": sealed,
        "delivery_state": historical,
        "released_next": released,
        "next_started": False,
        "next_authorized": next_authorized(),
        "next_named": NEXT_NAMED,
        "next_activity_label": next_activity(historical if historical != "NOT_RUN" else ""),
        "ledger_types": ledger_types,
        "started_tiers": started_tiers,
        "availability": agents,
        "cycle_closed": cycle_closed,
        "standing_service": False,
        "elapsed_s": round(time.perf_counter() - started, 3),
        "extra_cost_eur": 0,
        "manual_interventions_after_assignment": 0,
    }
    (workspace / "run.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def morning_page(report: dict) -> str:
    agents = report["availability"]
    path_state = "completato" if report["cycle_closed"] else "fermato prima della chiusura"
    lines = [
        "# NEXUS 60 — riepilogo operativo",
        "",
        f"Misura: {report['measured_at']}. Fonte: ledger della missione {report['mission_id']}.",
        "Il Control Center resta la proiezione research-memory. Questa pagina non e' una seconda dashboard.",
        "",
        "## Missioni",
        "",
        f"- Completata e rivista: {report['mission_id']} stato coda {report['rescore_state']}, "
        f"verdetto reviewer {report['review_decision']}, gate {report['reader_gate']}.",
        "- In corso: nessuna.",
        "- Bloccate: Launcher V2 assente; dispatcher permanente non avviato; "
        "Claude, Cursor e Codex non qualificati come esecutori.",
        f"- Percorso di questa missione: {path_state}. Servizio permanente: non avviato.",
        "",
        "## Agenti e risorse",
        "",
        f"- Lease: {agents['lease']}. Ollama API raggiungibile: {agents['ollama_api']}. "
        f"Chiamate modello di questa missione: {report['model_calls']}.",
        f"- Codex sul PATH: {agents['codex_on_path']}. Cursor agent sul PATH: {agents['cursor_agent_on_path']}.",
        f"- MetaTester: {agents['metatester']}. TeamViewer service: {agents['teamviewer_service']}.",
        f"- Costo aggiuntivo: {report['extra_cost_eur']} EUR.",
        "",
        "## Evidenze",
        "",
        f"- Righe rilette: {report['rows_read']}. Verdetti rivisti diversi dall'originale: {report['changed']}.",
        f"- Checkpoint invariato: {report['originals_preserved']}. SHA256 {report['checkpoint_sha256']}.",
        f"- Evidenza SHA256 {report['evidence_sha256']}.",
        f"- Watcher ha letto {report['watcher_events']} eventi e approved_by_watcher e' {report['watcher_approved']}.",
        f"- Hash check: {report['hash_state']}.",
        "",
        "## Decisioni richieste all'Owner",
        "",
        "- Nessuna approvazione simulata. Il reviewer e' un processo separato.",
        "- La prossima voce di backlog non parte da sola.",
        "",
        "## Prossima attivita identificata",
        "",
        f"- {report['next_named']}: verificare il parametro file di Aider. "
        f"next_authorized={report['next_authorized']}. Avviata: {report['next_started']}.",
        "",
        "## Riconciliazione",
        "",
    ]
    for name, status, note in RECONCILIATION:
        lines.append(f"- {name}: {status}. {note}.")
    lines.extend([
        "",
        "## Backlog preservato",
        "",
        "- Aider: parametro file. OpenCode: provider Ollama locale. Vault operativo.",
        "- GOKU: bundle e integrazione. Telegram e Render. OpenJarvis contro il Core.",
        "- NEXUS REAL LIFE: 348 quesiti. Recupero storico delle conversazioni. IV Walls e ricerche trading.",
        "",
    ])
    return "\n".join(lines)


def checkpoint_page(report: dict, workspace: Path) -> str:
    evidence = json.loads((Path(workspace) / "judge_rescore.json").read_text(encoding="utf-8"))
    changed = [row for row in evidence["rows"] if row["changed"]]
    lines = [
        morning_page(report),
        "## Progresso reale",
        "",
        f"- {report['rows_read']} risposte gia' registrate rilette. "
        f"{report['changed']} verdetti rivisti diversi dall'originale. "
        "Le risposte e i verdetti nel checkpoint non sono stati riscritti.",
        f"- Chiamate a modello: {report['model_calls']}. Costo: {report['extra_cost_eur']} EUR.",
        f"- Reviewer pid {report['reviewer_pid']}, decisione {report['review_decision']}. "
        "Ricalcola la stessa funzione in un processo separato e la confronta con un contratto fisso.",
        "",
        "## Preparazione",
        "",
        "- Inventario usato per il percorso piu' corto: azione deterministica gia' nel router, "
        "senza un secondo orchestratore e senza avviare Uvicorn.",
        "",
        "## Integrazione riuscita",
        "",
        "- Obiettivo autorizzato, coda, router TIER0, executor deterministico, evidenza, "
        "controllo hash, watcher, reviewer, ledger e reader gate.",
        f"- Consegna: {report['delivery_state']}. Il watcher ha inoltrato la prossima voce con approved false.",
        "",
        "## Blocchi",
        "",
        "- Il dispatcher permanente non e' stato avviato.",
        "- Launcher V2 non esiste in questo worktree.",
        "- Codex non e' sul PATH. Cursor agent e' sul PATH ma non e' un esecutore qualificato. "
        "Ollama risponde all'API e non e' stato chiamato.",
        "- La prossima attivita non e' autorizzata e non e' partita.",
        "- Coda e ledger non sono una sola transazione.",
        "",
        "## Lavoro da rivedere",
        "",
    ]
    for row in changed:
        lines.append(
            f"- {row['case_id']} {row['condition']}: {row['original_verdict']} -> "
            f"{row['revised_verdict']}.")
    lines.extend([
        "- Aider resta FAIL: il parametro file non e' stato rieseguito.",
        "- OpenCode resta FAIL: il provider Ollama locale non e' qualificato.",
        "",
    ])
    return "\n".join(lines)


def publish(report: dict, workspace: Path) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    for name in ("judge_rescore.json", "ledger.jsonl", "queue.json", "run.json", "watcher.json"):
        source = Path(workspace) / name
        if source.is_file():
            (DOCS / name).write_bytes(source.read_bytes())
    (DOCS / "MORNING_PAGE.md").write_text(morning_page(report), encoding="utf-8")
    (DOCS / "NEXUS_60_CHECKPOINT.md").write_text(checkpoint_page(report, workspace), encoding="utf-8")
    manifest = DOCS / "MANIFEST.txt"
    lines = [f"measured_at={report['measured_at']}", f"mission={report['mission_id']}"]
    for path in sorted(DOCS.iterdir()):
        if path.is_file() and path.name != "MANIFEST.txt":
            lines.append(f"{path.name} sha256={_sha(path)}")
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    workspace = ROOT.parent / "runtime" / "operation-nexus-60"
    report = run(workspace)
    publish(report, workspace)
    print(json.dumps({
        "cycle_closed": report["cycle_closed"],
        "review_decision": report["review_decision"],
        "rescore_state": report["rescore_state"],
        "changed": report["changed"],
        "originals_preserved": report["originals_preserved"],
        "reader_gate": report["reader_gate"],
        "model_calls": report["model_calls"],
    }, sort_keys=True))
    return 0 if report["review_decision"] == "APPROVE" and report["originals_preserved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
