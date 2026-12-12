"""Present each persisted verified result in the conversation that created it.

The research file is read only. No model is called and the source queue is not modified.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.conversational_delivery import (
    commit_presented, deliver_verified_notices, present_conversation)
from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
OUT = DOCS / "owner-presentation"
SOURCE = ROOT.parent / "runtime" / "operation-nexus-60-jarvis" / "models"
RESEARCH = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\NEXUS_REAL_LIFE_RESEARCH_CUMULATIVE_2026-12-10.md")
PRODUCT = "TASK_6BF8ED62F0AC"
ATTEMPT = "JARVIS-OWNER-01"


class _ClosedTelegram:
    def send(self, *_args, **_kwargs):
        raise AssertionError("telegram must stay closed")


def _rome() -> str:
    return datetime.now(timezone(timedelta(hours=1))).strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _service(workspace: Path) -> JarvisService:
    return JarvisService(
        queue_path=workspace / "queue.json", ledger_path=workspace / "ledger.jsonl",
        conversation_path=workspace / "conversation.json")


def _message(user_id="owner"):
    return {
        "message_id": f"msg-{user_id}", "user_id": user_id, "channel": "LOCAL",
        "conversation_id": "jarvis-local", "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": "Qual è il risultato?", "attachments": [],
        "reply_to": None, "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _copy(workspace: Path, task_ids: set[str]) -> None:
    records = json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))
    selected = {task_id: records[task_id] for task_id in task_ids}
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "queue.json").write_text(json.dumps(selected, indent=2) + "\n", encoding="utf-8")
    lines = []
    for raw in (SOURCE / "ledger.jsonl").read_bytes().splitlines():
        if not raw.strip():
            continue
        if json.loads(raw).get("task_id") in task_ids:
            lines.append(raw)
    (workspace / "ledger.jsonl").write_bytes(b"\n".join(lines) + b"\n")
    shutil.copyfile(SOURCE / "conversation.json", workspace / "conversation.json")


def _counts(service: JarvisService) -> dict:
    events = service.ledger.read_all()
    return {
        "NOTIFICATION_SENT": sum(1 for event in events if event["event_type"] == "NOTIFICATION_SENT"),
        "RESULT_DELIVERED": sum(1 for event in events if event["event_type"] == "RESULT_DELIVERED"),
    }


def _run(workspace: Path, task_ids: set[str]) -> dict:
    _copy(workspace, task_ids)
    service = _service(workspace)
    service.conversation_store.update("jarvis-local", user_id="owner")
    watcher = DeliveryWatcher(service.ledger.path, workspace / "watcher.json")
    commit_presented(service, watcher)
    held = [event.get("event_id") for event in watcher.read_pending()
            if event.get("event_type") == "TASK_COMPLETED"]
    engine = NotificationEngine(service, _ClosedTelegram(), minimum_telegram="IMPORTANT")
    deliver_verified_notices(service, engine)
    question = service.handle(_message())
    presented = present_conversation(service, _message())
    commit_presented(service, watcher)
    released = [event.get("event_id") for event in watcher.read_pending()
                if event.get("event_type") == "TASK_COMPLETED"]
    before = _counts(service)
    restarted = _service(workspace)
    again = present_conversation(restarted, _message())
    deliver_verified_notices(restarted, NotificationEngine(
        restarted, _ClosedTelegram(), minimum_telegram="IMPORTANT"))
    outsider = present_conversation(restarted, _message("intruder"))
    return {
        "task_ids": sorted(task_ids),
        "held_before_receipt": held,
        "pending_after_receipt": released,
        "question_status": question.get("status"),
        "question_summary": question.get("summary"),
        "presented": presented,
        "restarted": again,
        "outsider": outsider,
        "counts_before_replay": before,
        "counts_after_replay": _counts(restarted),
        "last_result": restarted.conversation_store.get("jarvis-local").get("last_result"),
        "visualized": False,
        "owner_acknowledged": False,
    }


def _research_receipt() -> dict:
    text = RESEARCH.read_text(encoding="utf-8")
    return {
        "source": str(RESEARCH),
        "source_sha256": _sha(RESEARCH),
        "version_consulted": "V1.17-B",
        "version_headings_present": [line[3:].strip() for line in text.splitlines()
                                     if line.startswith("## V1.17")],
        "protocols_are_certified": False,
        "knowledge_recovered": [
            "P01: do not lose the logical completion between state and the ledger.",
            "P02: the same payload is replayed once; a different payload is a conflict.",
            "P14: a crash before the durable receipt must be recoverable without a second effect.",
            "P17: another identity does not read this conversation.",
            "P23: do not collapse several results into one interruption or an implicit approval.",
            "P26: one logical notice per verified completion, on the ledger, without Telegram.",
            "F-RL-21: a cursor that moves before the receipt can hide a delivery.",
        ],
        "decision": "Each verified mission receives its own RESULT_DELIVERED and a list item. "
                    "A generic question stays AMBIGUOUS. The delivery cursor moves only after that receipt.",
        "not_used": ["ResearchMemory", "Vault knowledge search", "Control Center", "local_chat_cli"],
        "limits": [
            "The protocols were not executed as their full fixtures.",
            "poll() still checkpoints before its caller acts.",
            "release_next still records consumed before a later enqueue.",
            "No rendered Owner screen and no attested Owner confirmation.",
            "One process only; the ledger has no uniqueness constraint.",
        ],
    }


def _page(report: dict) -> str:
    multi = report["multiple"]
    single = report["single"]
    items = multi["presented"]["items"]
    lines = [
        "# NEXUS 60 — Morning Page, presentazione all'Owner",
        "",
        f"Tentativo: {ATTEMPT}. Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "Fonte di ricerca: V1.17-B del cumulativo REAL LIFE, in sola lettura. I protocolli sono criteri candidati, non capacità certificate.",
        "",
        "## Progresso funzionale",
        "",
        "- Ogni missione verificata della conversazione `jarvis-local` ha una presentazione distinta.",
    ]
    for item in items:
        lines.append(f"- `{item['task_id']}`: {item['summary']}")
    lines.extend([
        f"- La domanda generica resta {multi['question_status']}: {multi['question_summary']}",
        "- Il campo last_result della conversazione con tre missioni resta vuoto. Nessuna missione è stata scelta al posto delle altre.",
        f"- Dopo una nuova istanza le voci sono {len(multi['restarted']['items'])}.",
        f"- Replay: `RESULT_DELIVERED` {multi['counts_before_replay']['RESULT_DELIVERED']} prima e "
        f"{multi['counts_after_replay']['RESULT_DELIVERED']} dopo.",
        f"- Un'identità diversa riceve {multi['outsider']['reason']} e {len(multi['outsider']['items'])} voci.",
        "",
        "## Preparazione e integrazione",
        "",
        "- Il consumer è la proiezione conversazionale autenticata. Non è il Control Center e non è Jarvis Desktop.",
        "- `visualized` è false: nessuna finestra è stata aperta. Non è una visualizzazione reale.",
        f"- La missione unica continua a scrivere last_result: {single['last_result']}.",
        f"- Prima della ricevuta il cursore trattiene {len(multi['held_before_receipt'])} eventi `TASK_COMPLETED`. "
        f"Dopo la ricevuta ne restano {len(multi['pending_after_receipt'])}.",
        "- `poll()` non è stato cambiato: per i chiamanti esistenti anticipa ancora l'offset. "
        "`release_next` marca ancora `consumed` prima di un enqueue durevole.",
        "",
        "## Ancora da qualificare",
        "",
        "- La conferma dell'Owner è false. `RESULT_DELIVERED` non è quella conferma.",
        "- Non c'è una garanzia exactly-once tra più processi.",
        "- P23 e P26 non sono stati eseguiti con le loro fixture complete.",
        "- Research Memory e il Vault non sono stati usati: non c'è stata un'importazione.",
        "",
        "## F-RL-19 e F-RL-20",
        "",
        f"- F-RL-19 resta remaining_after_stop={report['preserved']['frl19_remaining_after_stop']}, "
        f"resumed_steps={report['preserved']['frl19_resumed_steps']}.",
        f"- La discesa di Aider a {report['preserved']['ram_violation_min_free_gb']} GiB resta registrata.",
        "",
        "## Prossimo collegamento",
        "",
        "- Un'azione dell'Owner attestata, su una superficie realmente aperta, che non usi `RESULT_DELIVERED` come conferma.",
        "",
    ])
    return "\n".join(lines)


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("multiple.json", "single.json", "research_use.json", "run.json"):
        source = Path(report["workspace"]) / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_OWNER_CHECKPOINT.md").write_text(page, encoding="utf-8")
    lines = [f"attempt={ATTEMPT}", f"base_oid={report['base_oid']}",
             f"measured_at={report['measured_at']}",
             f"research_sha256={report['research']['source_sha256']}"]
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "MANIFEST.txt":
            lines.append(f"{path.name} sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")
    (OUT / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git_oid() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True,
        timeout=15, check=False)
    oid = (proc.stdout or "").strip().lower()
    if len(oid) != 40:
        raise RuntimeError("git identity is not a 40-character oid")
    return oid


def main() -> int:
    queue_before = _sha(SOURCE / "queue.json")
    ledger_before = _sha(SOURCE / "ledger.jsonl")
    research_before = _sha(RESEARCH)
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-owner"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    records = json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))
    multiple = _run(workspace / "multiple", set(records))
    single = _run(workspace / "single", {PRODUCT})
    if _sha(SOURCE / "queue.json") != queue_before or _sha(SOURCE / "ledger.jsonl") != ledger_before:
        raise RuntimeError("the persisted queue or ledger was modified")
    if _sha(RESEARCH) != research_before:
        raise RuntimeError("the research file was modified")
    if multiple["last_result"] not in (None, ""):
        raise RuntimeError("the three-mission conversation selected one result")
    if multiple["question_status"] != "AMBIGUOUS":
        raise RuntimeError("the generic question selected one result")
    research = _research_receipt()
    preserved = {
        "frl19_remaining_after_stop": json.loads(
            (DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))["remaining_after_stop"],
        "frl19_resumed_steps": json.loads(
            (DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))["resumed_steps"],
        "ram_violation_min_free_gb": json.loads(
            (DOCS / "local-intelligence" / "aider.json").read_text(encoding="utf-8")).get("min_free_gb"),
    }
    (workspace / "multiple.json").write_text(json.dumps(multiple, indent=2) + "\n", encoding="utf-8")
    (workspace / "single.json").write_text(json.dumps(single, indent=2) + "\n", encoding="utf-8")
    (workspace / "research_use.json").write_text(json.dumps(research, indent=2) + "\n", encoding="utf-8")
    report = {
        "workspace": str(workspace), "attempt": ATTEMPT, "measured_at": _rome(),
        "base_oid": _git_oid(), "multiple": multiple, "single": single,
        "research": research, "preserved": preserved, "model_calls": 0,
        "premium_calls": 0, "telegram_called": False, "permanent_service": False,
        "visualized": False, "owner_acknowledged": False, "exactly_once": False,
    }
    (workspace / "run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "attempt": ATTEMPT,
        "items": [(item["task_id"], item["summary"]) for item in multiple["presented"]["items"]],
        "question": multiple["question_status"],
        "replay_delivered": multiple["counts_after_replay"]["RESULT_DELIVERED"],
        "held": multiple["held_before_receipt"],
        "visualized": False,
        "owner_acknowledged": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
