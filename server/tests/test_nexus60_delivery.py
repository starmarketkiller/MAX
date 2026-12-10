"""Proactive delivery of a verified result. No model call and no Telegram."""
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.conversational_delivery import deliver_verified_notices, read_delivered_notice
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


def _engine(service):
    return NotificationEngine(service, Telegram(), minimum_telegram="IMPORTANT")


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
        "tasks": len(service.queue.list_all()),
    }


def test_a_verified_completion_is_delivered_and_survives_replay(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=WORK))
    service = _service(root)
    created = service.handle(_message(CASES["product_17_19"]["phrase"]))
    _complete(service, created["task_id"], "Risposta verificata: answer=323")
    first = deliver_verified_notices(service, _engine(service))
    notice = next(item for item in first["notices"] if item["task_id"] == created["task_id"])
    assert notice["generated"] is True
    assert notice["persisted"] is True
    assert notice["delivered"] is True
    assert first["owner_acknowledged"] is False
    assert first["exactly_once"] is False
    assert _counts(service) == {"sent": 1, "delivered": 1, "tasks": 1}
    stored = service.conversation_store.get("conv-a")
    assert stored["last_result"] == "Risposta verificata: answer=323"
    assert stored["user_id"] == "owner"

    restarted = _service(root)
    reread = read_delivered_notice(restarted, _message("leggi"))
    assert reread["summary"] == "Risposta verificata: answer=323"
    assert reread["owner_acknowledged"] is False
    assert _counts(restarted) == {"sent": 1, "delivered": 1, "tasks": 1}
    deliver_verified_notices(restarted, _engine(restarted))
    assert _counts(restarted) == {"sent": 1, "delivered": 1, "tasks": 1}


def test_negative_delivery_controls(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=WORK))
    service = _service(root)
    first = service.handle(_message(CASES["product_17_19"]["phrase"], "conv-a"))
    second = service.handle(_message(CASES["bottles"]["phrase"], "conv-b"))
    _complete(service, first["task_id"], "Risposta verificata: answer=111")
    _complete(service, second["task_id"], "Risposta verificata: answer=222")
    deliver_verified_notices(service, _engine(service))
    own = read_delivered_notice(service, _message("leggi", "conv-a"))
    other = read_delivered_notice(service, _message("leggi", "conv-b"))
    assert own["summary"] == "Risposta verificata: answer=111"
    assert other["summary"] == "Risposta verificata: answer=222"
    outsider = read_delivered_notice(service, _message("leggi", "conv-a", user_id="intruder"))
    assert outsider["reason"] == "IDENTITY"
    assert "111" not in outsider.get("summary", "")

    mixed = _service(Path(tempfile.mkdtemp(dir=WORK)))
    left = mixed.handle(_message(CASES["product_17_19"]["phrase"], "conv-mix"))
    right = mixed.handle(_message(CASES["bottles"]["phrase"], "conv-mix"))
    _complete(mixed, left["task_id"], "Risposta verificata: answer=111")
    _complete(mixed, right["task_id"], "Risposta verificata: answer=222")
    mixed_result = deliver_verified_notices(mixed, _engine(mixed))
    assert all(item["reason"] == "AMBIGUOUS" for item in mixed_result["notices"])
    assert mixed.conversation_store.get("conv-mix").get("last_result") in (None, "")
    ambiguous = read_delivered_notice(mixed, _message("leggi", "conv-mix"))
    assert ambiguous["status"] == "AMBIGUOUS"
    assert "111" not in ambiguous["summary"] and "222" not in ambiguous["summary"]
    assert _counts(mixed)["sent"] == 2
    deliver_verified_notices(mixed, _engine(mixed))
    assert _counts(mixed)["sent"] == 2

    running = _service(Path(tempfile.mkdtemp(dir=WORK)))
    running.handle(_message(CASES["product_17_19"]["phrase"], "conv-run"))
    assert deliver_verified_notices(running, _engine(running))["notices"][0]["reason"] == "NOT_ELIGIBLE"
    assert _counts(running)["sent"] == 0

    blocked = _service(Path(tempfile.mkdtemp(dir=WORK)))
    blocked_task = blocked.handle(_message(CASES["product_17_19"]["phrase"], "conv-block"))
    blocked.queue.transition(blocked_task["task_id"], "BLOCKED")
    blocked.ledger.append("TASK_COMPLETED", blocked_task["task_id"], {"handler": "local_cognitive"},
                          actor="orchestrator_v1_core")
    assert deliver_verified_notices(blocked, _engine(blocked))["notices"][0]["reason"] == "NOT_ELIGIBLE"
    assert _counts(blocked)["sent"] == 0

    invalid = _service(Path(tempfile.mkdtemp(dir=WORK)))
    invalid_task = invalid.handle(_message(CASES["product_17_19"]["phrase"], "conv-bad"))
    _complete(invalid, invalid_task["task_id"], "Risposta non verificata", passed=False)
    assert deliver_verified_notices(invalid, _engine(invalid))["notices"][0]["reason"] == "NOT_ELIGIBLE"
    assert _counts(invalid)["sent"] == 0

    conflict = _service(Path(tempfile.mkdtemp(dir=WORK)))
    conflict_task = conflict.handle(_message(CASES["product_17_19"]["phrase"]))
    _complete(conflict, conflict_task["task_id"], "Risposta verificata: answer=323")
    conflict.ledger.append("NOTIFICATION_SENT", conflict_task["task_id"], {
        "channel": "LEDGER", "priority": "INFO", "summary": "un altro risultato",
    }, actor="notification_engine")
    refused = deliver_verified_notices(conflict, _engine(conflict))
    assert refused["notices"][0]["reason"] == "CONFLICT"
    assert _counts(conflict)["sent"] == 1
    assert conflict.conversation_store.get("conv-a").get("last_result") in (None, "")


def test_interruptions_do_not_become_an_owner_receipt(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    WORK.mkdir(parents=True, exist_ok=True)
    generated = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = generated.handle(_message(CASES["product_17_19"]["phrase"]))
    _complete(generated, created["task_id"], "Risposta verificata: answer=323")

    def fail_append(*_args, **_kwargs):
        raise RuntimeError("interrupt before persistence")

    monkeypatch.setattr(generated.ledger, "append", fail_append)
    try:
        deliver_verified_notices(generated, _engine(generated))
    except RuntimeError:
        pass
    else:
        raise AssertionError("the persistence interrupt must surface")
    monkeypatch.undo()
    assert _counts(generated)["sent"] == 0
    assert generated.conversation_store.get("conv-a").get("last_result") in (None, "")

    persisted = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = persisted.handle(_message(CASES["product_17_19"]["phrase"]))
    _complete(persisted, created["task_id"], "Risposta verificata: answer=323")

    def fail_update(*_args, **_kwargs):
        raise RuntimeError("interrupt before conversation delivery")

    monkeypatch.setattr(persisted.conversation_store, "update", fail_update)
    try:
        deliver_verified_notices(persisted, _engine(persisted))
    except RuntimeError:
        pass
    else:
        raise AssertionError("the delivery interrupt must surface")
    monkeypatch.undo()
    assert _counts(persisted)["sent"] == 1
    assert persisted.conversation_store.get("conv-a").get("last_result") in (None, "")
    deliver_verified_notices(persisted, _engine(persisted))
    assert _counts(persisted) == {"sent": 1, "delivered": 1, "tasks": 1}

    receipt = _service(Path(tempfile.mkdtemp(dir=WORK)))
    created = receipt.handle(_message(CASES["product_17_19"]["phrase"]))
    _complete(receipt, created["task_id"], "Risposta verificata: answer=323")
    original = receipt.ledger.append

    def fail_receipt(event_type, *args, **kwargs):
        if event_type == "RESULT_DELIVERED":
            raise RuntimeError("interrupt before receipt")
        return original(event_type, *args, **kwargs)

    monkeypatch.setattr(receipt.ledger, "append", fail_receipt)
    try:
        deliver_verified_notices(receipt, _engine(receipt))
    except RuntimeError:
        pass
    else:
        raise AssertionError("the receipt interrupt must surface")
    monkeypatch.undo()
    assert receipt.conversation_store.get("conv-a")["last_result"] == "Risposta verificata: answer=323"
    assert _counts(receipt)["delivered"] == 0
    deliver_verified_notices(receipt, _engine(receipt))
    assert _counts(receipt) == {"sent": 1, "delivered": 1, "tasks": 1}
    assert read_delivered_notice(receipt, _message("leggi"))["owner_acknowledged"] is False
