"""Conversational continuity over the persisted JARVIS-LOCAL-01 result.

The product mission is not inferred again. Previous evidence directories are not written.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
OUT = DOCS / "conversational-continuity"
SOURCE = ROOT.parent / "runtime" / "operation-nexus-60-jarvis" / "models"
PRODUCT = "TASK_6BF8ED62F0AC"
ATTEMPT = "JARVIS-CONV-01"


def _rome(moment: datetime | None = None) -> str:
    value = moment or datetime.now(timezone(timedelta(hours=1)))
    return value.strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _message(text, conversation_id, user_id="owner"):
    return {
        "message_id": f"msg-{abs(hash((text, conversation_id, user_id))) % 10**8}",
        "user_id": user_id, "channel": "LOCAL", "conversation_id": conversation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": text, "attachments": [], "reply_to": None,
        "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _service(workspace: Path) -> JarvisService:
    workspace.mkdir(parents=True, exist_ok=True)
    return JarvisService(
        queue_path=workspace / "queue.json", ledger_path=workspace / "ledger.jsonl",
        conversation_path=workspace / "conversation.json")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_source() -> dict:
    return json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))


def _write_queue(workspace: Path, records: dict) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "queue.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")


def _ask(service: JarvisService, text: str, conversation_id: str, user_id: str = "owner") -> dict:
    service.conversation_store.update(conversation_id, user_id=user_id)
    return service.handle(_message(text, conversation_id, user_id))


def demonstrate_persisted(workspace: Path) -> dict:
    records = _load_source()
    product = records[PRODUCT]
    _write_queue(workspace / "single", {PRODUCT: product})
    service = _service(workspace / "single")
    before = len(service.queue.list_all())
    result = _ask(service, "Qual è il risultato?", "jarvis-local")
    finished = _ask(service, "Hai finito?", "jarvis-local")
    after = len(service.queue.list_all())
    restarted = _service(workspace / "single")
    reread = _ask(restarted, "Qual è il risultato?", "jarvis-local")
    _write_queue(workspace / "ambiguous", records)
    mixed = _service(workspace / "ambiguous")
    ambiguous = _ask(mixed, "Qual è il risultato?", "jarvis-local")
    return {
        "attempt": ATTEMPT,
        "source_queue_sha256": _sha(SOURCE / "queue.json"),
        "product_task_id": PRODUCT,
        "same_conversation": {
            "summary": result.get("summary"),
            "status": result.get("status"),
            "finished_summary": finished.get("summary"),
            "tasks_before": before,
            "tasks_after": after,
            "model_calls": 0,
        },
        "restarted_instance": {"summary": reread.get("summary"), "status": reread.get("status")},
        "ambiguous_real_conversation": {
            "status": ambiguous.get("status"),
            "summary": ambiguous.get("summary"),
            "mission_count": (ambiguous.get("details") or {}).get("mission_count"),
        },
    }


def demonstrate_notice(workspace: Path) -> dict:
    service = _service(workspace)

    class Telegram:
        def send(self, *_args, **_kwargs):
            raise AssertionError("telegram must stay closed")

    engine = NotificationEngine(service, Telegram(), minimum_telegram="IMPORTANT")
    delivered = engine.notify("INFO", "owner", {
        "task_id": PRODUCT, "summary": "Risposta verificata: answer=323"})
    return {
        "attempt": ATTEMPT,
        "candidate": "completamento della missione nella conversazione di origine",
        "generated": delivered["sent"],
        "delivery_channel": delivered["channel"],
        "telegram_called": False,
        "receipt": "NOTIFICATION_SENT" in Path(service.ledger.path).read_text(encoding="utf-8"),
        "permanent_service": False,
    }


def _preserved_notes() -> dict:
    continuation = json.loads((DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))
    aider = json.loads((DOCS / "local-intelligence" / "aider.json").read_text(encoding="utf-8"))
    return {
        "frl19_remaining_after_stop": continuation["remaining_after_stop"],
        "frl19_resumed_steps": continuation["resumed_steps"],
        "ram_violation_min_free_gb": aider.get("min_free_gb"),
        "ram_violation_attempt": "local-intelligence Aider clamp",
    }


def _page(report: dict) -> str:
    same = report["persisted"]["same_conversation"]
    restarted = report["persisted"]["restarted_instance"]
    ambiguous = report["persisted"]["ambiguous_real_conversation"]
    notice = report["notice"]
    notes = report["preserved"]
    return "\n".join([
        "# NEXUS 60 — Morning Page, continuità conversazionale",
        "",
        f"Tentativo: {ATTEMPT}. Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "Le evidenze precedenti non sono state riscritte. Nessuna nuova inferenza.",
        "",
        "## Continuità conversazionale dimostrata",
        "",
        f"- Nella conversazione `jarvis-local`, con l'identità `owner`, «Qual è il risultato?» "
        f"restituisce: {same['summary']}.",
        f"- «Hai finito?» restituisce: {same['finished_summary']}.",
        f"- Task prima e dopo le due domande: {same['tasks_before']} e {same['tasks_after']}. "
        "Chiamate modello: 0.",
        "",
        "## Persistenza dopo riavvio",
        "",
        f"- Una nuova istanza di JarvisService, sugli stessi file, restituisce: {restarted['summary']}.",
        "",
        "## Controlli negativi",
        "",
        f"- La conversazione reale con tre missioni risponde {ambiguous['status']}: {ambiguous['summary']}",
        "- Due conversazioni, una missione in corso, una missione bloccata, un'identità diversa, "
        "una domanda duplicata e un contesto scaduto sono coperti dai test deterministici.",
        "",
        "## Consegna proattiva",
        "",
        f"- Candidata: {notice['candidate']}.",
        f"- Generata: {notice['generated']}. Canale: {notice['delivery_channel']}. "
        f"Ricevuta sul ledger: {notice['receipt']}.",
        "- Telegram non è stato chiamato. Nessun servizio permanente è stato avviato.",
        "",
        "## Disponibilità operativa permanente",
        "",
        "- Il dispatcher non è in esecuzione. La notifica non è agganciata al ciclo permanente.",
        "",
        "## F-RL-19 e F-RL-20",
        "",
        f"- F-RL-19 resta remaining_after_stop={notes['frl19_remaining_after_stop']}, "
        f"resumed_steps={notes['frl19_resumed_steps']}.",
        f"- La violazione RAM di Aider resta {notes['ram_violation_min_free_gb']} GiB "
        f"({notes['ram_violation_attempt']}). Le soglie non sono state abbassate.",
        "",
        "## Prossimo collegamento",
        "",
        "- Agganciare la notifica INFO già esistente al completamento, nella stessa conversazione, "
        "senza aprire Telegram e senza un servizio permanente.",
        "",
    ])


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("persisted.json", "notice.json", "run.json"):
        source = Path(report["workspace"]) / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_CONTINUITY_CHECKPOINT.md").write_text(page, encoding="utf-8")
    lines = [f"attempt={ATTEMPT}", f"base_oid={report['base_oid']}",
             f"measured_at={report['measured_at']}", f"source_sha256={report['source_sha256']}"]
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
    before = _sha(SOURCE / "queue.json")
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-continuity"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    workspace.mkdir(parents=True)
    persisted = demonstrate_persisted(workspace)
    notice = demonstrate_notice(workspace / "notice")
    after = _sha(SOURCE / "queue.json")
    if before != after:
        raise RuntimeError("the persisted queue was modified")
    (workspace / "persisted.json").write_text(json.dumps(persisted, indent=2) + "\n", encoding="utf-8")
    (workspace / "notice.json").write_text(json.dumps(notice, indent=2) + "\n", encoding="utf-8")
    report = {
        "workspace": str(workspace), "attempt": ATTEMPT, "measured_at": _rome(),
        "base_oid": _git_oid(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "persisted": persisted, "notice": notice, "preserved": _preserved_notes(),
        "source_queue_unchanged": True, "model_calls": 0, "premium_calls": 0,
        "manual_interventions": 0,
    }
    (workspace / "run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "attempt": ATTEMPT,
        "result": persisted["same_conversation"]["summary"],
        "restarted": persisted["restarted_instance"]["summary"],
        "ambiguous": persisted["ambiguous_real_conversation"]["status"],
        "notice": notice["delivery_channel"],
        "model_calls": 0,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
