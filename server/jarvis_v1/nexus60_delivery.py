"""Deliver the persisted JARVIS-LOCAL-01 result into its own conversation.

No model is called. The source queue and ledger are not modified.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.conversational_delivery import deliver_verified_notices, read_delivered_notice
from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
OUT = DOCS / "proactive-delivery"
SOURCE = ROOT.parent / "runtime" / "operation-nexus-60-jarvis" / "models"
PRODUCT = "TASK_6BF8ED62F0AC"
ATTEMPT = "JARVIS-DELIVERY-01"


class _ClosedTelegram:
    def send(self, *_args, **_kwargs):
        raise AssertionError("telegram must stay closed")


def _rome(moment: datetime | None = None) -> str:
    value = moment or datetime.now(timezone(timedelta(hours=1)))
    return value.strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _service(workspace: Path) -> JarvisService:
    return JarvisService(
        queue_path=workspace / "queue.json", ledger_path=workspace / "ledger.jsonl",
        conversation_path=workspace / "conversation.json")


def _message(conversation_id, user_id="owner"):
    return {
        "message_id": f"msg-read-{conversation_id}-{user_id}", "user_id": user_id,
        "channel": "LOCAL", "conversation_id": conversation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": "leggi la notifica", "attachments": [],
        "reply_to": None, "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _copy_workspace(workspace: Path, task_ids: set[str]) -> None:
    records = json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))
    selected = {task_id: records[task_id] for task_id in task_ids}
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "queue.json").write_text(json.dumps(selected, indent=2) + "\n", encoding="utf-8")
    lines = []
    for raw in (SOURCE / "ledger.jsonl").read_bytes().splitlines():
        if not raw.strip():
            continue
        event = json.loads(raw)
        if event.get("task_id") in task_ids:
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
    _copy_workspace(workspace, task_ids)
    service = _service(workspace)
    service.conversation_store.update("jarvis-local", user_id="owner")
    engine = NotificationEngine(service, _ClosedTelegram(), minimum_telegram="IMPORTANT")
    first = deliver_verified_notices(service, engine)
    notice = read_delivered_notice(service, _message("jarvis-local"))
    restarted = _service(workspace)
    reread = read_delivered_notice(restarted, _message("jarvis-local"))
    before = _counts(restarted)
    deliver_verified_notices(restarted, NotificationEngine(
        restarted, _ClosedTelegram(), minimum_telegram="IMPORTANT"))
    outsider = read_delivered_notice(restarted, _message("jarvis-local", user_id="intruder"))
    return {
        "task_ids": sorted(task_ids),
        "first": first,
        "notice": notice,
        "restarted": reread,
        "counts_before_replay": before,
        "counts_after_replay": _counts(restarted),
        "outsider": outsider,
        "last_result": restarted.conversation_store.get("jarvis-local").get("last_result"),
    }


def _preserved() -> dict:
    continuation = json.loads((DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))
    aider = json.loads((DOCS / "local-intelligence" / "aider.json").read_text(encoding="utf-8"))
    return {
        "frl19_remaining_after_stop": continuation["remaining_after_stop"],
        "frl19_resumed_steps": continuation["resumed_steps"],
        "ram_violation_min_free_gb": aider.get("min_free_gb"),
    }


def _page(report: dict) -> str:
    single = report["single"]
    mixed = report["ambiguous"]
    notes = report["preserved"]
    notice = single["notice"]
    return "\n".join([
        "# NEXUS 60 — Morning Page, consegna proattiva",
        "",
        f"Tentativo: {ATTEMPT}. Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "Il risultato 323 non è stato ricalcolato. Telegram non è stato chiamato. Nessun servizio è rimasto avviato.",
        "",
        "## Stati, con i nomi già presenti nel sistema",
        "",
        "- NOTIFICATION_CANDIDATE: record di coda `COMPLETED` con `verifier.passed` vero e evento `TASK_COMPLETED` già sul ledger. Non è un nuovo tipo di evento.",
        "- NOTIFICATION_GENERATED: la risposta è costruita in memoria da `build_task_result`. Non è durevole.",
        "- NOTIFICATION_PERSISTED: evento esistente `NOTIFICATION_SENT`, canale `LEDGER`, priorità `INFO`.",
        "- NOTIFICATION_DELIVERED: `last_result` nella conversazione di origine, poi evento esistente `RESULT_DELIVERED`.",
        "- DELIVERY_ACKNOWLEDGED: non esiste un evento che significhi che l'Owner ha letto il messaggio. `owner_acknowledged` resta false.",
        "",
        "## Consegna della missione unica",
        "",
        "- Il workspace di questa prova contiene solo `TASK_6BF8ED62F0AC`, copiato dal risultato già verificato.",
        f"- «{notice.get('summary')}» è in `jarvis-local` per l'identità `owner`, senza una domanda «Hai finito?».",
        f"- Dopo una nuova istanza il testo resta «{single['restarted'].get('summary')}».",
        f"- Replay: `NOTIFICATION_SENT` {single['counts_before_replay']['NOTIFICATION_SENT']} prima e "
        f"{single['counts_after_replay']['NOTIFICATION_SENT']} dopo; "
        f"`RESULT_DELIVERED` {single['counts_before_replay']['RESULT_DELIVERED']} prima e "
        f"{single['counts_after_replay']['RESULT_DELIVERED']} dopo.",
        "- Questo replay è a processo singolo. Il ledger non ha un vincolo di unicità: non è una garanzia exactly-once.",
        "",
        "## Controlli negativi",
        "",
        "- La conversazione reale con tre missioni verificate non scrive un risultato unico. "
        f"La lettura è {mixed['notice']['status']}.",
        f"- Un'identità diversa riceve {single['outsider']['reason']}.",
        "- Missione non completata, missione non verificata, payload in conflitto e le tre interruzioni "
        "(prima della persistenza, prima della consegna in conversazione, prima di `RESULT_DELIVERED`) "
        "sono nei test deterministici. La ripresa non duplica `NOTIFICATION_SENT`.",
        "",
        "## F-RL-19, F-RL-20, F-RL-21",
        "",
        f"- F-RL-19 resta remaining_after_stop={notes['frl19_remaining_after_stop']}, "
        f"resumed_steps={notes['frl19_resumed_steps']}.",
        f"- La discesa di Aider a {notes['ram_violation_min_free_gb']} GiB resta registrata. Le soglie non sono state abbassate.",
        "- F-RL-21 resta aperto: il watcher persiste l'offset prima della ricevuta a valle. Qui non viene dichiarato exactly-once.",
        "",
        "## Disponibilità permanente",
        "",
        "- Il dispatcher non è in esecuzione. La consegna è una passata richiamata, non un servizio.",
        "",
        "## Prossimo collegamento",
        "",
        "- Una ricevuta dell'Owner, distinta da `RESULT_DELIVERED`, quando esisterà un canale letto davvero. Non è questo tentativo.",
        "",
    ])


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("single.json", "ambiguous.json", "run.json"):
        source = Path(report["workspace"]) / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_DELIVERY_CHECKPOINT.md").write_text(page, encoding="utf-8")
    lines = [f"attempt={ATTEMPT}", f"base_oid={report['base_oid']}",
             f"measured_at={report['measured_at']}",
             f"source_queue_sha256={report['source_queue_sha256']}",
             f"source_ledger_sha256={report['source_ledger_sha256']}"]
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
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-delivery"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    records = json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))
    single = _run(workspace / "single", {PRODUCT})
    ambiguous = _run(workspace / "ambiguous", set(records))
    if _sha(SOURCE / "queue.json") != queue_before or _sha(SOURCE / "ledger.jsonl") != ledger_before:
        raise RuntimeError("the persisted queue or ledger was modified")
    (workspace / "single.json").write_text(json.dumps(single, indent=2) + "\n", encoding="utf-8")
    (workspace / "ambiguous.json").write_text(json.dumps(ambiguous, indent=2) + "\n", encoding="utf-8")
    report = {
        "workspace": str(workspace), "attempt": ATTEMPT, "measured_at": _rome(),
        "base_oid": _git_oid(), "source_queue_sha256": queue_before,
        "source_ledger_sha256": ledger_before, "single": single, "ambiguous": ambiguous,
        "preserved": _preserved(), "model_calls": 0, "premium_calls": 0,
        "telegram_called": False, "permanent_service": False, "exactly_once": False,
        "owner_acknowledged": False,
    }
    (workspace / "run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "attempt": ATTEMPT,
        "delivered": single["notice"].get("summary"),
        "restarted": single["restarted"].get("summary"),
        "replay_sent": single["counts_after_replay"]["NOTIFICATION_SENT"],
        "ambiguous": ambiguous["notice"]["status"],
        "owner_acknowledged": False,
        "exactly_once": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
