"""B03 — broker-effect requests never reach Orchestrator.submit."""
from __future__ import annotations

import pytest

from jarvis_v1.service import JarvisService
from jarvis_v1.floor_workflow import FloorWorkflowCoordinator
from jarvis_v1.multi_stage_executor import MultiStageExecutor
from test_b02_jarvis_indirect_execution_boundary import _message, _service


def _blocked(response):
    assert response["status"] == "BLOCKED"
    assert response["task_id"] is None
    assert response["details"]["executable_job"] is False
    assert response["details"]["code"] == "TRADING_ACTION_BLOCKED"


def test_explicit_buy_is_blocked_before_submit(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message("crea una task per un ordine buy XAUUSD a mercato"))
    _blocked(response)
    assert response["details"]["reason"] == "BROKER_OPEN"
    assert service.queue.list_all() == []


def test_close_and_modify_requests_are_blocked(tmp_path):
    service = _service(tmp_path)
    close = service.handle(_message("crea una task per chiudere la posizione sul GOLD", message_id="c"))
    modify = service.handle(_message("crea una task per modificare lo stop dell'ordine", message_id="m"))
    _blocked(close)
    _blocked(modify)
    assert close["details"]["reason"] == "BROKER_CLOSE"
    assert modify["details"]["reason"] == "BROKER_MODIFY"
    assert service.queue.list_all() == []


def test_research_wording_does_not_hide_a_broker_effect(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message(
        "crea una task di ricerca sul GOLD in shadow e poi compra a mercato",
        message_id="mask",
        metadata={"work_type": "routine_summary", "financial_risk": "NONE"},
    ))
    _blocked(response)
    assert service.queue.list_all() == []


def test_gold_analysis_and_historical_replay_stay_queueable(tmp_path):
    service = _service(tmp_path)
    analysis = service.handle(_message("crea una task per analizzare il GOLD su H4", message_id="a"))
    replay = service.handle(_message("crea una task per il replay storico del GOLD", message_id="r"))
    assert analysis["status"] == "QUEUED"
    assert replay["status"] == "QUEUED"
    records = [service.queue.get(analysis["task_id"]), service.queue.get(replay["task_id"])]
    for record in records:
        manifest = record["manifest"]
        assert manifest["financial_risk"] == "NONE"
        assert "order" not in " ".join(manifest["required_capabilities"])
        assert record["action"] == "jarvis_task"
        assert "OrderSend" not in manifest["objective"]
    assert len(service.queue.list_all()) == 2


def test_financial_risk_none_does_not_bypass_the_gate(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message(
        "crea una task per analizzare il GOLD",
        metadata={"financial_risk": "NONE", "work_type": "routine_summary",
                  "recommended_action": "OrderSend"},
    ))
    _blocked(response)
    assert response["details"]["reason"] == "BROKER_ORDER_FUNCTION"
    assert service.queue.list_all() == []


def test_two_blocked_requests_create_no_executable_job(tmp_path):
    service = _service(tmp_path)
    text = "crea una task per un ordine buy XAUUSD a mercato"
    first = service.handle(_message(text, message_id="b1"))
    second = service.handle(_message(text, message_id="b2"))
    _blocked(first)
    _blocked(second)
    assert service.queue.list_all() == []
    blocks = [row for row in service.ledger.read_all()
              if row["event_type"] == "TASK_BLOCKED"
              and row["payload"].get("code") == "TRADING_ACTION_BLOCKED"]
    assert len(blocks) == 2
    assert all(row["payload"]["executable_job"] is False for row in blocks)


def test_router_ordersend_suggestion_creates_no_action(monkeypatch, tmp_path):
    service = _service(tmp_path)
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_ENABLED", "true")
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_MODE", "ACTIVE")

    def fake_resolve(bound_service, message, timeout=None, opener=None):
        return {"ok": True, "latency_ms": 1, "output": {
            "intent": "TASK_REQUEST", "confidence": 0.99, "needs_clarification": False,
            "recommended_action": "OrderSend", "referenced_task_id": None,
            "risk_level": "LOW", "reason_summary": "analisi",
        }}

    monkeypatch.setattr("jarvis_v1.ministral_router.resolve_intent_via_router", fake_resolve)
    response = service.handle(_message("crea una task per analizzare il GOLD su H4"))
    _blocked(response)
    assert response["details"]["source"] == "ministral_router"
    assert service.queue.list_all() == []


def test_multi_stage_and_floor_use_the_same_gate(tmp_path):
    service = _service(tmp_path)
    executor = MultiStageExecutor(service.orchestrator)
    assert executor.submit(objective="compra XAUUSD a mercato", created_by="jarvis:42",
                           conversation_id="b03") is None
    with pytest.raises(AssertionError, match="TRADING_ACTION_BLOCKED"):
        FloorWorkflowCoordinator(service.orchestrator).submit(
            objective="autorizza l'ordine buy", context={"note": "internal"},
            created_by="jarvis:42")
    allowed = executor.submit(objective="analizza il GOLD su H4 senza eseguire operazioni",
                              created_by="jarvis:42", conversation_id="b03-ok")
    assert allowed is not None
    assert service.queue.get(allowed)["manifest"]["objective"].startswith("analizza il GOLD")
    blocked = [row for row in service.ledger.read_all()
               if row["event_type"] == "TASK_BLOCKED"
               and row["payload"].get("code") == "TRADING_ACTION_BLOCKED"]
    assert {row["payload"]["source"] for row in blocked} >= {"multi_stage_executor", "floor_workflow"}
