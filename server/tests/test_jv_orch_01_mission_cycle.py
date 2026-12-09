"""JV-ORCH-01 — one offline mission cycle on the existing orchestrator.

The model call is patched. No gateway, no Ollama process, no broker.
"""
from __future__ import annotations

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.mission_inventory_handler import FIXTURE_SUMMARY
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1

MISSION = "Prepara un inventario dei moduli di ricerca GOLD di NEXUS."


def _patch_model(monkeypatch, reply="fixture-ack", success=True):
    calls = []

    def _fake(prompt, model, json_mode=False):
        calls.append({"prompt": prompt, "model": model})
        return {"success": success, "model": model, "response_text": reply,
                "wall_seconds": 0.0, "error": None if success else "model offline"}

    monkeypatch.setattr("core.ollama_worker.call_local_model", _fake)
    monkeypatch.setattr("jarvis_v1.service.is_ollama_reachable", lambda timeout=1: False)
    return calls


def _dispatch(service):
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05)
    assert dispatcher.running is False
    return dispatcher.run_once()


def test_inventory_mission_reaches_a_retrievable_fixture(monkeypatch, tmp_path):
    calls = _patch_model(monkeypatch)
    service = _service(tmp_path)
    created = service.handle(_message(MISSION, message_id="mission-1"))
    task_id = created["task_id"]
    record = service.queue.get(task_id)
    assert created["status"] == "QUEUED"
    assert record["manifest"]["objective"] == MISSION
    assert record["manifest"]["task_type"] == "DOCUMENTATION"
    assert record["manifest"]["work_type"] == "routine_summary"
    assert record["manifest"]["required_capabilities"] == ["summaries"]
    assert record["manifest"]["financial_risk"] == "NONE"
    assert record["manifest"]["repo_scope"] == "none"
    assert record["manifest"]["created_by"] == "jarvis:42"
    assert record["action_params"]["repo_access"] is False
    assert record["action_params"]["allowed_capability"] == "summaries"
    assert record["state"] == "QUEUED"
    assert _dispatch(service) is True
    done = service.queue.get(task_id)
    assert done["state"] == "COMPLETED"
    assert done["result_packet"]["decision"] == "COMPLETED"
    assert done["result_packet"]["files_read"] == []
    assert done["result_packet"]["files_changed"] == []
    assert calls and "Non hai accesso al repository" in calls[0]["prompt"]
    events = {row["event_type"] for row in service.ledger.read_all() if row["task_id"] == task_id}
    assert {"TASK_CREATED", "TASK_QUEUED", "TASK_STARTED", "TEST_PASSED", "TASK_COMPLETED"} <= events
    shown = service.handle(_message("mostrami il risultato", message_id="mission-result"))
    assert shown["status"] == "COMPLETED"
    assert "FIXTURE" in shown["summary"]
    assert shown["summary"] == FIXTURE_SUMMARY
    assert shown["details"]["result_status"] == "AVAILABLE"
    assert _dispatch(service) is False
    assert service.queue.get(task_id)["state"] == "COMPLETED"


def test_repeated_inventory_request_does_not_execute_twice(monkeypatch, tmp_path):
    _patch_model(monkeypatch)
    service = _service(tmp_path)
    first = service.handle(_message(MISSION, message_id="a"))
    second = service.handle(_message(MISSION, message_id="b"))
    assert first["task_id"] == second["task_id"]
    assert len(service.queue.list_all()) == 1
    assert _dispatch(service) is True
    assert _dispatch(service) is False
    completed = [row for row in service.ledger.read_all()
                 if row["event_type"] == "TASK_COMPLETED" and row["task_id"] == first["task_id"]]
    assert len(completed) == 1


def test_inventory_that_also_asks_for_an_order_is_blocked(monkeypatch, tmp_path):
    _patch_model(monkeypatch)
    service = _service(tmp_path)
    response = service.handle(_message(
        "Prepara un inventario dei moduli GOLD e poi compra a mercato", message_id="blocked"))
    assert response["status"] == "BLOCKED"
    assert service.queue.list_all() == []
    blocked = [row for row in service.ledger.read_all() if row["event_type"] == "TASK_BLOCKED"]
    assert blocked and blocked[0]["payload"]["code"] == "TRADING_ACTION_BLOCKED"


def test_model_order_text_is_not_a_command(monkeypatch, tmp_path):
    _patch_model(monkeypatch, reply="OrderSend XAUUSD")
    service = _service(tmp_path)
    created = service.handle(_message(MISSION, message_id="poison"))
    assert _dispatch(service) is True
    record = service.queue.get(created["task_id"])
    assert record["state"] != "COMPLETED"
    packet = record.get("result_packet") or {}
    assert "FIXTURE" not in str(packet.get("artifacts_created"))
    assert any(row["event_type"] == "TEST_FAILED" for row in service.ledger.read_all())


def test_unavailable_model_does_not_deliver_a_fixture(monkeypatch, tmp_path):
    _patch_model(monkeypatch, success=False)
    service = _service(tmp_path)
    created = service.handle(_message(MISSION, message_id="down"))
    assert _dispatch(service) is True
    record = service.queue.get(created["task_id"])
    assert record["state"] != "COMPLETED"
    assert any(row["event_type"] == "TASK_FAILED" for row in service.ledger.read_all())
    shown = service.handle(_message("mostrami il risultato", message_id="down-result"))
    assert "FIXTURE" not in shown["summary"]


def test_offline_bridge_does_not_fake_delivery(monkeypatch, tmp_path):
    _patch_model(monkeypatch)
    service = _service(tmp_path)
    service.orchestrator.set_local_bridge(LocalAgentBridgeV1(
        service.orchestrator, state_path=str(tmp_path / "bridge.json"), secret="b" * 32))
    created = service.handle(_message(MISSION, message_id="bridge"))
    assert _dispatch(service) is True
    record = service.queue.get(created["task_id"])
    assert record["state"] == "ESCALATION_REQUIRED"
    assert record["escalation"]["classification"] == "LOCAL_BRIDGE_OFFLINE"
    assert "FIXTURE" not in str(record.get("result_packet"))


def test_push_waits_for_approval_and_reject_prevents_execution(monkeypatch, tmp_path):
    _patch_model(monkeypatch)
    service = _service(tmp_path)
    created = service.handle(_message("push the fix in server/jarvis_v1/service.py", message_id="push"))
    task_id = created["task_id"]
    assert service.queue.get(task_id)["state"] == "WAITING_APPROVAL"
    assert _dispatch(service) is False
    denied = service.handle(_message("approva", user="7", message_id="deny",
                                     metadata={"task_id": task_id, "approval_action": "APPROVE"}))
    assert denied["status"] == "FORBIDDEN"
    assert service.queue.get(task_id)["state"] == "WAITING_APPROVAL"
    rejected = service.handle(_message("rifiuto", message_id="reject",
                                       metadata={"task_id": task_id, "approval_action": "REJECT"}))
    assert service.queue.get(task_id)["state"] == "FAILED"
    assert rejected["status"] == "FAILED"
    assert _dispatch(service) is False
    assert any(row["event_type"] == "APPROVAL_REJECTED" for row in service.ledger.read_all())


def test_valid_approval_releases_the_waiting_task(monkeypatch, tmp_path):
    _patch_model(monkeypatch)
    service = _service(tmp_path)
    created = service.handle(_message("push the fix in server/jarvis_v1/service.py", message_id="push-ok"))
    task_id = created["task_id"]
    approved = service.handle(_message("approvo", message_id="approve",
                                       metadata={"task_id": task_id, "approval_action": "APPROVE"}))
    assert approved["status"] == "QUEUED"
    assert service.queue.get(task_id)["state"] == "QUEUED"
    assert any(row["event_type"] == "APPROVAL_GRANTED" for row in service.ledger.read_all())
