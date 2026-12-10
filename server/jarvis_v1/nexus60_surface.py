"""Open the Jarvis window on the three persisted results and capture it.

No model is called. The research file and the source queue are not modified.
The read-confirmation control is not used.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis_v1.conversational_delivery import deliver_verified_notices
from jarvis_v1.desktop_surface import DesktopSurface, acknowledge_reading
from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DOCS = ROOT / "docs" / "operation-nexus-60"
OUT = DOCS / "owner-surface"
SOURCE = ROOT.parent / "runtime" / "operation-nexus-60-jarvis" / "models"
RESEARCH = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\NEXUS_REAL_LIFE_RESEARCH_CUMULATIVE_2026-12-10.md")
PRIOR = DOCS / "owner-presentation" / "research_use.json"
ATTEMPT = "JARVIS-SURFACE-01"


class _ClosedTelegram:
    def send(self, *_args, **_kwargs):
        raise AssertionError("telegram must stay closed")


class _Memory(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _rome() -> str:
    return datetime.now(timezone(timedelta(hours=1))).strftime("%Y-%m-%d %H:%M:%S Europe/Rome")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _free_gb() -> float:
    status = _Memory()
    status.dwLength = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return round(status.ullAvailPhys / (1024 ** 3), 3)


def _message(user_id="owner"):
    return {
        "message_id": f"msg-{user_id}", "user_id": user_id, "channel": "LOCAL",
        "conversation_id": "jarvis-local", "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": "Qual è il risultato?", "attachments": [],
        "reply_to": None, "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _service(workspace: Path) -> JarvisService:
    return JarvisService(
        queue_path=workspace / "queue.json", ledger_path=workspace / "ledger.jsonl",
        conversation_path=workspace / "conversation.json")


def _copy(workspace: Path) -> None:
    records = json.loads((SOURCE / "queue.json").read_text(encoding="utf-8"))
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "queue.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    task_ids = set(records)
    lines = []
    for raw in (SOURCE / "ledger.jsonl").read_bytes().splitlines():
        if raw.strip() and json.loads(raw).get("task_id") in task_ids:
            lines.append(raw)
    (workspace / "ledger.jsonl").write_bytes(b"\n".join(lines) + b"\n")
    shutil.copyfile(SOURCE / "conversation.json", workspace / "conversation.json")


def _counts(service: JarvisService) -> dict:
    events = service.ledger.read_all()
    return {
        "NOTIFICATION_SENT": sum(1 for event in events if event["event_type"] == "NOTIFICATION_SENT"),
        "RESULT_DELIVERED": sum(1 for event in events if event["event_type"] == "RESULT_DELIVERED"),
        "OWNER_READ_CONFIRMED": sum(1 for event in events if event["event_type"] == "OWNER_READ_CONFIRMED"),
    }


def _research() -> dict:
    text = RESEARCH.read_text(encoding="utf-8")
    return {
        "source": str(RESEARCH),
        "source_sha256": _sha(RESEARCH),
        "prior_receipt": str(PRIOR),
        "prior_receipt_sha256": _sha(PRIOR),
        "version_consulted": "V1.17-C",
        "version_headings_present": [line[3:].strip() for line in text.splitlines()
                                     if line.startswith("## V1.17")],
        "protocols_are_certified": False,
        "knowledge_applied": [
            "V1.17-C: the previous projection was not a real window.",
            "P17: another identity does not see the three results.",
            "P23: the window lists the missions and does not turn a generic question into one choice.",
            "P02 and P14: closing and reopening does not add a receipt.",
            "F-RL-21: poll() and release_next stay as they are; the finding remains open.",
        ],
        "decision": "Open the missing Jarvis window on the existing projection. "
                    "Do not click the read confirmation.",
        "not_used": ["ResearchMemory", "Vault", "Control Center", "Telegram", "poll", "release_next"],
    }


def _page(report: dict) -> str:
    shown = report["opened"]["texts"]
    return "\n".join([
        "# NEXUS 60 — Morning Page, superficie dell'Owner",
        "",
        f"Tentativo: {ATTEMPT}. Misura: {report['measured_at']}. OID di partenza: `{report['base_oid']}`.",
        "Fonte di ricerca: V1.17-C, in sola lettura. I protocolli restano criteri candidati.",
        "",
        "## Finestra aperta",
        "",
        f"- Processo {report['opened']['capture']['pid']}, finestra {report['opened']['capture']['hwnd']}.",
        "- La cattura è `window-open.png`. Dopo la chiusura, la riapertura è `window-reopened.png`.",
        "- Testo nella finestra:",
        *[f"  - {line}" for line in shown if line.startswith("TASK_") or line.startswith("Risposta")],
        f"- Il pulsante «Ho letto» non è stato premuto: clicked={report['opened']['clicked']}.",
        f"- Alla riapertura le voci sono identiche: {report['reopened_same']}. "
        f"`RESULT_DELIVERED` resta {report['counts_after']['RESULT_DELIVERED']}. "
        f"`OWNER_READ_CONFIRMED` resta {report['counts_after']['OWNER_READ_CONFIRMED']}.",
        "",
        "## Distinzioni",
        "",
        "- Risultato persistito: i tre record già verificati, 42, 323 e 48.",
        "- Proiezione conversazionale: la lista per `jarvis-local` e `owner`.",
        "- Rendering effettivo: la finestra Jarvis catturata, non un file JSON.",
        "- Ricevuta tecnica: `RESULT_DELIVERED`, una per missione.",
        "- Conferma dell'Owner: false. Il controllo è predisposto e non è stato usato.",
        f"- La domanda generica resta {report['question_status']}.",
        "",
        "## Ancora aperto",
        "",
        "- Nessuna disponibilità permanente: il processo della finestra è terminato.",
        "- Nessuna garanzia exactly-once tra più processi.",
        "- F-RL-21 resta aperto. `poll()` anticipa ancora l'offset e `release_next` marca `consumed` prima dell'enqueue. Non sono stati modificati.",
        f"- F-RL-19 resta remaining_after_stop={report['preserved']['remaining_after_stop']}, "
        f"resumed_steps={report['preserved']['resumed_steps']}.",
        f"- La discesa di Aider a {report['preserved']['ram_violation_min_free_gb']} GiB resta registrata. "
        f"RAM libera durante la finestra: {report['free_gb']} GiB. Soglie invariate.",
        "",
        "## Prossimo collegamento",
        "",
        "- L'Owner preme «Ho letto» di persona. Solo allora la conferma può diventare vera, e non è l'approvazione di una missione.",
        "",
    ])


def publish(report: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    workspace = Path(report["workspace"])
    for name in ("run.json", "research_use.json", "window-open.png", "window-reopened.png"):
        source = workspace / name
        if source.is_file():
            (OUT / name).write_bytes(source.read_bytes())
    page = _page(report)
    (OUT / "MORNING_PAGE.md").write_text(page, encoding="utf-8")
    (OUT / "NEXUS_60_SURFACE_CHECKPOINT.md").write_text(page, encoding="utf-8")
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
    research_before = _sha(RESEARCH)
    workspace = ROOT.parent / "runtime" / "operation-nexus-60-surface"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    _copy(workspace)
    service = _service(workspace)
    service.conversation_store.update("jarvis-local", user_id="owner")
    deliver_verified_notices(service, NotificationEngine(
        service, _ClosedTelegram(), minimum_telegram="IMPORTANT"))
    before = _counts(service)
    free_gb = _free_gb()
    opened = DesktopSurface(service, _message())
    capture = opened.capture(workspace / "window-open.png")
    texts = opened.texts()
    clicked = opened.clicked
    opened.close()
    reopened = DesktopSurface(service, _message())
    reopened.capture(workspace / "window-reopened.png")
    same = reopened.texts() == texts
    reopened.close()
    question = service.handle(_message())
    harness = acknowledge_reading(service, _message(), [], attested=True, actor="harness")
    if _sha(SOURCE / "queue.json") != queue_before or _sha(RESEARCH) != research_before:
        raise RuntimeError("a source file was modified")
    if harness["owner_acknowledged"] or clicked:
        raise RuntimeError("the Owner confirmation was simulated")
    report = {
        "workspace": str(workspace), "attempt": ATTEMPT, "measured_at": _rome(),
        "base_oid": _git_oid(), "free_gb": free_gb,
        "opened": {"texts": texts, "capture": capture, "clicked": clicked},
        "reopened_same": same, "counts_before": before, "counts_after": _counts(service),
        "question_status": question.get("status"), "question_summary": question.get("summary"),
        "owner_acknowledged": False, "visualized": True, "permanent_service": False,
        "exactly_once": False, "model_calls": 0, "premium_calls": 0,
        "research": _research(),
        "preserved": {
            "remaining_after_stop": json.loads((DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))["remaining_after_stop"],
            "resumed_steps": json.loads((DOCS / "continuation" / "run.json").read_text(encoding="utf-8"))["resumed_steps"],
            "ram_violation_min_free_gb": json.loads((DOCS / "local-intelligence" / "aider.json").read_text(encoding="utf-8")).get("min_free_gb"),
        },
    }
    (workspace / "research_use.json").write_text(
        json.dumps(report["research"], indent=2) + "\n", encoding="utf-8")
    (workspace / "run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    publish(report)
    print(json.dumps({
        "attempt": ATTEMPT, "same": same, "clicked": clicked,
        "delivered": report["counts_after"]["RESULT_DELIVERED"],
        "owner": report["counts_after"]["OWNER_READ_CONFIRMED"],
        "question": question.get("status"), "free_gb": free_gb,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
