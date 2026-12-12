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
