"""Review-required status is read-only and never a verified receipt."""
from types import SimpleNamespace
import pytest
from jarvis_v1.conversational_delivery import present_conversation, assess_review_required

class Store:
    def freshness(self, cid):
        return "active" if cid == "conv" else "missing"
    def get(self, cid):
        return {"user_id": "owner"}

def fixture():
    record = {"task_id": "task", "state": "COMPLETED",
              "action_params": {"conversation_id": "conv", "user_id": "owner"},
              "result_packet": {"decision": "COMPLETED", "confidence": "UNKNOWN",
                                "verifier": {"ran": False, "passed": False}}}
    events = [{"task_id": "task", "event_type": "TASK_COMPLETED"}]
    service = SimpleNamespace(queue=SimpleNamespace(list_all=lambda: [record]),
        ledger=SimpleNamespace(read_all=lambda: events),
        conversation_store=Store(), should_notify=lambda *args: True)
    return service, record, events

def test_review_projection_is_distinct_and_repeatable():
    service, record, events = fixture()
    msg = {"conversation_id": "conv", "user_id": "owner"}
    first = present_conversation(service, msg)
    assert first == present_conversation(service, msg)
    item, = first["items"]
    assert item["review_status"] == "REVIEW_REQUIRED"
    assert item["technical_receipt"] is None
    assert item["verifier_passed"] is False
    assert item["owner_acknowledged"] is False
    assert len(events) == 1
    assert record["state"] == "COMPLETED"
    assert present_conversation(service, dict(msg, user_id="intruder"))["items"] == []
    assert present_conversation(service, dict(msg, conversation_id="other"))["items"] == []

@pytest.mark.parametrize("change", ["failed_verifier", "missing_verifier", "missing_identity",
                                    "wrong_identity", "missing_event", "waiting", "high"])
def test_review_projection_refuses_ineligible_records(change):
    service, record, events = fixture()
    packet = record["result_packet"]
    if change == "failed_verifier":
        packet["verifier"]["ran"] = True
    elif change == "missing_verifier":
        packet.pop("verifier")
    elif change == "missing_identity":
        record["action_params"].pop("user_id")
    elif change == "wrong_identity":
        record["action_params"]["user_id"] = "intruder"
    elif change == "missing_event":
        events.clear()
    elif change == "waiting":
        record["state"] = "WAITING_APPROVAL"
    elif change == "high":
        packet["confidence"] = "HIGH"
    assert assess_review_required(service, record) is None


def test_review_projection_persisted_service_recreation(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from jarvis_v1.service import JarvisService
    from jarvis_v1.local_cognitive import CASES
    from jarvis_v1.conversational_delivery import deliver_verified_notices
    from jarvis_v1.notifications import NotificationEngine
    def forbidden(*args, **kwargs):
        raise AssertionError("external action forbidden")
    monkeypatch.setattr("jarvis_v1.service.call_local_model", forbidden)
    def service():
        return JarvisService(queue_path=tmp_path / "queue.json",
            ledger_path=tmp_path / "ledger.jsonl", conversation_path=tmp_path / "conversation.json")
    msg = {"message_id": "review-fixture", "user_id": "owner", "channel": "TEST",
        "conversation_id": "conv", "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": CASES["product_17_19"]["phrase"], "attachments": [],
        "reply_to": None, "request_class": None, "priority": "NORMAL", "metadata": {}}
    original = service()
    task_id = original.handle(msg)["task_id"]
    original.queue.transition(task_id, "RUNNING")
    original.queue.transition(task_id, "COMPLETED", result_packet={
        "decision": "COMPLETED", "confidence": "UNKNOWN",
        "verifier": {"ran": False, "passed": False, "errors": []}})
    original.ledger.append("TASK_COMPLETED", task_id, {"handler": "fixture"}, actor="orchestrator_v1_core")
    first = present_conversation(original, msg)
    assert len(first["items"]) == 1
    assert first["items"][0]["review_status"] == "REVIEW_REQUIRED"
    reopened = service()
    before = reopened.ledger.read_all()
    assert present_conversation(reopened, msg) == first
    engine = NotificationEngine(reopened, SimpleNamespace(send=forbidden), minimum_telegram="IMPORTANT")
    assert deliver_verified_notices(reopened, engine)["notices"][0]["eligible"] is False
    assert reopened.ledger.read_all() == before
    assert present_conversation(reopened, dict(msg, user_id="intruder"))["items"] == []
    assert reopened.queue.get(task_id)["state"] == "COMPLETED"
