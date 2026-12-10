"""The desktop window renders persisted results and does not confirm for the Owner."""
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.conversational_delivery import deliver_verified_notices
from jarvis_v1.desktop_surface import DesktopSurface, acknowledge_reading
from jarvis_v1.local_cognitive import CASES
from jarvis_v1.ministral_task_compiler import encode_bounded_output
from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


class Telegram:
    def send(self, *_args, **_kwargs):
        raise AssertionError("telegram must stay closed")


def _message(text, conversation_id="conv-a", user_id="owner"):
    return {
        "message_id": f"msg-{text}-{conversation_id}-{user_id}", "user_id": user_id,
        "channel": "TEST", "conversation_id": conversation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": text, "attachments": [], "reply_to": None,
        "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _service(path):
    return JarvisService(queue_path=path / "queue.json", ledger_path=path / "ledger.jsonl",
                         conversation_path=path / "conversation.json")


def _complete(service, task_id, summary, passed=True):
    service.queue.transition(task_id, "RUNNING")
    service.queue.transition(task_id, "COMPLETED", result_packet={
        "decision": "COMPLETED",
        "verifier": {"ran": True, "passed": passed, "errors": []},
        "artifacts_created": [encode_bounded_output(
            "local_cognitive", task_id, {"summary": summary})],
    })
    service.ledger.append("TASK_COMPLETED", task_id, {"handler": "local_cognitive"},
                          actor="orchestrator_v1_core")


def _counts(service):
    events = service.ledger.read_all()
    return {
        "sent": sum(1 for event in events if event["event_type"] == "NOTIFICATION_SENT"),
        "delivered": sum(1 for event in events if event["event_type"] == "RESULT_DELIVERED"),
        "owner": sum(1 for event in events if event["event_type"] == "OWNER_READ_CONFIRMED"),
    }


def _prepare(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=WORK))
    service = _service(root)
    first = service.handle(_message(CASES["product_17_19"]["phrase"]))
    second = service.handle(_message(CASES["destination"]["phrase"]))
    third = service.handle(_message(CASES["bottles"]["phrase"]))
    _complete(service, first["task_id"], "Risposta verificata: answer=323")
    _complete(service, second["task_id"], "Risposta verificata: order_id=42")
    _complete(service, third["task_id"], "Risposta verificata: answer=48")
    deliver_verified_notices(service, NotificationEngine(service, Telegram(), minimum_telegram="IMPORTANT"))
    return service


def test_the_window_shows_three_results_and_reopens_without_duplication(monkeypatch):
    service = _prepare(monkeypatch)
    before = _counts(service)
    surface = DesktopSurface(service, _message("leggi"))
    first_texts = surface.texts()
    shown = "\n".join(first_texts)
    assert "answer=323" in shown and "order_id=42" in shown and "answer=48" in shown
    assert surface.clicked is False
    assert "non registrata" in shown
    surface.close()
    again = DesktopSurface(service, _message("leggi"))
    assert again.texts() == first_texts
    again.close()
    assert _counts(service) == before
    question = service.handle(_message("Qual è il risultato?"))
    assert question["status"] == "AMBIGUOUS"
    assert "323" not in question["summary"]


def test_negative_surface_controls(monkeypatch):
    service = _prepare(monkeypatch)
    outsider = DesktopSurface(service, _message("leggi", user_id="intruder"))
    outsider_text = "\n".join(outsider.texts())
    outsider.close()
    assert "IDENTITY" in outsider_text
    assert "323" not in outsider_text and "42" not in outsider_text and "48" not in outsider_text

    blocked = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = blocked.handle(_message(CASES["product_17_19"]["phrase"], "conv-block"))
    _complete(blocked, created["task_id"], "Risposta non verificata", passed=False)
    blocked.ledger.append("RESULT_DELIVERED", created["task_id"], {
        "channel": "LEDGER", "summary": "Risposta non verificata", "conversation_id": "conv-block",
    }, actor="jarvis_service")
    hidden = DesktopSurface(blocked, _message("leggi", "conv-block"))
    hidden_text = "\n".join(hidden.texts())
    hidden.close()
    assert "non verificata" not in hidden_text

    invalid = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = invalid.handle(_message(CASES["product_17_19"]["phrase"], "conv-bad"))
    _complete(invalid, created["task_id"], "Risposta verificata: answer=323")
    invalid.ledger.append("RESULT_DELIVERED", created["task_id"], {
        "channel": "LEDGER", "summary": "risultato diverso", "conversation_id": "conv-bad",
    }, actor="jarvis_service")
    refused = DesktopSurface(invalid, _message("leggi", "conv-bad"))
    refused_text = "\n".join(refused.texts())
    refused.close()
    assert "323" not in refused_text

    duplicate = _prepare(monkeypatch)
    task_id = next(item["task_id"] for item in duplicate.queue.list_all()
                   if "323" in "".join(item.get("result_packet", {}).get("artifacts_created") or []))
    before = _counts(duplicate)
    duplicate.ledger.append("RESULT_DELIVERED", task_id, {
        "channel": "LEDGER", "summary": "Risposta verificata: answer=323",
        "conversation_id": "conv-a",
    }, actor="jarvis_service")
    surface = DesktopSurface(duplicate, _message("leggi"))
    text = "\n".join(surface.texts())
    surface.close()
    assert text.count("answer=323") == 1
    assert _counts(duplicate)["owner"] == 0
    assert before["owner"] == 0

    interrupted = _prepare(monkeypatch)
    count = _counts(interrupted)
    opened = DesktopSurface(interrupted, _message("leggi"))
    opened.close()
    reopened = DesktopSurface(interrupted, _message("leggi"))
    assert "answer=48" in "\n".join(reopened.texts())
    reopened.close()
    assert _counts(interrupted) == count

    refused_ack = acknowledge_reading(service, _message("leggi"), ["TASK_X"],
                                      attested=True, actor="harness")
    assert refused_ack == {"owner_acknowledged": False, "written": False,
                           "mission_approved": False, "reason": "NOT_OWNER_ACTION"}
    assert _counts(service)["owner"] == 0
