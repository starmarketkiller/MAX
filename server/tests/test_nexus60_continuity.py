"""Conversational result retrieval. No model call."""
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.local_cognitive import CASES
from jarvis_v1.ministral_task_compiler import encode_bounded_output
from jarvis_v1.notifications import NotificationEngine
from jarvis_v1.service import JarvisService

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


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


def _finish(service, task_id, summary):
    service.queue.transition(task_id, "RUNNING")
    service.queue.transition(task_id, "COMPLETED", result_packet={
        "decision": "COMPLETED",
        "artifacts_created": [encode_bounded_output(
            "local_cognitive", task_id, {"summary": summary})],
    })


def test_the_same_conversation_returns_its_result_after_a_new_instance(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=WORK))
    service = _service(root)
    created = service.handle(_message(CASES["product_17_19"]["phrase"]))
    _finish(service, created["task_id"], "Risposta verificata: answer=323")
    before = {item["task_id"] for item in service.queue.list_all()}
    answer = service.handle(_message("Qual è il risultato?"))
    again = service.handle(_message("Hai finito?"))
    after = {item["task_id"] for item in service.queue.list_all()}
    assert after == before
    assert "323" in answer["summary"]
    assert "323" in again["summary"]
    restarted = _service(root)
    reread = restarted.handle(_message("Qual è il risultato?"))
    assert "323" in reread["summary"]
    assert {item["task_id"] for item in restarted.queue.list_all()} == before


def test_negative_controls_stay_inside_the_conversation(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=WORK))
    service = _service(root)
    first = service.handle(_message(CASES["product_17_19"]["phrase"], "conv-a"))
    second = service.handle(_message(CASES["bottles"]["phrase"], "conv-b"))
    _finish(service, first["task_id"], "Risposta verificata: answer=111")
    _finish(service, second["task_id"], "Risposta verificata: answer=222")
    own = service.handle(_message("Qual è il risultato?", "conv-a"))
    other = service.handle(_message("Qual è il risultato?", "conv-b"))
    assert "111" in own["summary"] and "222" not in own["summary"]
    assert "222" in other["summary"] and "111" not in other["summary"]

    mixed = _service(Path(tempfile.mkdtemp(dir=WORK)))
    left = mixed.handle(_message(CASES["product_17_19"]["phrase"], "conv-mix"))
    right = mixed.handle(_message(CASES["bottles"]["phrase"], "conv-mix"))
    _finish(mixed, left["task_id"], "Risposta verificata: answer=111")
    _finish(mixed, right["task_id"], "Risposta verificata: answer=222")
    ambiguous = mixed.handle(_message("Qual è il risultato?", "conv-mix"))
    assert ambiguous["status"] == "AMBIGUOUS"
    assert "111" not in ambiguous["summary"] and "222" not in ambiguous["summary"]

    running = _service(Path(tempfile.mkdtemp(dir=WORK)))
    running.handle(_message(CASES["product_17_19"]["phrase"], "conv-run"))
    progress = running.handle(_message("Hai finito?", "conv-run"))
    assert progress["status"] == "QUEUED"
    assert len(running.queue.list_all()) == 1

    blocked = _service(Path(tempfile.mkdtemp(dir=WORK)))
    blocked_task = blocked.handle(_message(CASES["product_17_19"]["phrase"], "conv-block"))
    blocked.queue.transition(blocked_task["task_id"], "BLOCKED")
    failed = blocked.handle(_message("Qual è il risultato?", "conv-block"))
    assert failed["status"] == "BLOCKED"
    assert "323" not in failed["summary"]

    outsider = service.handle(_message("Qual è il risultato?", "conv-a", user_id="intruder"))
    assert outsider["details"]["reason"] == "IDENTITY"
    assert "111" not in outsider["summary"]

    duplicate_root = Path(tempfile.mkdtemp(dir=WORK))
    duplicate = _service(duplicate_root)
    created = duplicate.handle(_message(CASES["product_17_19"]["phrase"]))
    _finish(duplicate, created["task_id"], "Risposta verificata: answer=323")
    duplicate.handle(_message("Qual è il risultato?"))
    duplicate.handle(_message("Qual è il risultato?"))
    assert len(duplicate.queue.list_all()) == 1

    stale = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = stale.handle(_message(CASES["product_17_19"]["phrase"]))
    _finish(stale, created["task_id"], "Risposta verificata: answer=323")
    raw = stale.conversation_store._load()
    raw["conv-a"]["updated_at"] = "2020-01-01T00:00:00+00:00"
    stale.conversation_store._save(raw)
    expired = stale.handle(_message("Qual è il risultato?"))
    assert expired["details"]["reason"] == "STALE"
    assert "323" not in expired["summary"]


def test_completion_notice_is_ledger_only():
    WORK.mkdir(parents=True, exist_ok=True)
    service = _service(Path(tempfile.mkdtemp(dir=WORK)))

    class Telegram:
        def send(self, *_args, **_kwargs):
            raise AssertionError("telegram must stay closed")

    engine = NotificationEngine(service, Telegram(), minimum_telegram="IMPORTANT")
    delivered = engine.notify("INFO", "chat-1", {"task_id": "TASK_LOCAL", "summary": "fatto"})
    assert delivered["channel"] == "LEDGER"
    assert delivered["sent"] is True
    text = Path(service.ledger.path).read_text(encoding="utf-8")
    assert "NOTIFICATION_SENT" in text
