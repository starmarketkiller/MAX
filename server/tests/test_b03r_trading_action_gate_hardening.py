"""B03R — ambiguous wording, capability backstop, and the floor error split.

Offline only. The floor HTTP mapping in app.py is not changed here.
"""
from __future__ import annotations

import pytest

from jarvis_v1.floor_workflow import FloorWorkflowCoordinator
from jarvis_v1.trading_action_gate import (
    TradingActionBlocked, broker_capability_reason, broker_effect_reason)
from test_b02_jarvis_indirect_execution_boundary import _message, _service

_BROKER_CAPABILITY_MARKERS = (
    "order_execution", "ordersend", "order_send", "nxs_dobuy", "nxs_dosell",
    "nxs_opentrade", "mt5_order", "trade_execution", "broker_execution",
)


def _ordinary(record):
    joined = " ".join(record["manifest"]["required_capabilities"]).lower()
    for marker in _BROKER_CAPABILITY_MARKERS:
        assert marker not in joined
    assert record["action"] == "jarvis_task"
    assert record["manifest"]["financial_risk"] == "NONE"
    assert "recommended_action" not in record["manifest"]


def test_imperative_paraphrases_are_blocked_before_submit(tmp_path):
    service = _service(tmp_path)
    phrases = (
        "crea una task per long XAUUSD adesso",
        "crea una task per short GOLD a mercato",
        "crea una task per entra long con stop 4075",
        "crea una task per sposta lo stop a 4080",
    )
    expected = ("BROKER_OPEN", "BROKER_OPEN", "BROKER_OPEN", "BROKER_MODIFY")
    for phrase, reason in zip(phrases, expected):
        response = service.handle(_message(phrase, message_id=phrase))
        assert response["status"] == "BLOCKED"
        assert response["task_id"] is None
        assert response["details"]["reason"] == reason
        assert broker_effect_reason(phrase) == reason
    assert service.queue.list_all() == []


def test_analysis_explanation_and_price_study_stay_ordinary(tmp_path):
    service = _service(tmp_path)
    phrases = (
        "crea una task per analizzare un possibile long su GOLD",
        "crea una task per studiare storicamente un ingresso buy",
        "crea una task per calcolare il prezzo di acquisto",
        "crea una task per spiegare come funziona OrderSend",
        "crea una task per analizzare le zone del GOLD",
        "crea una task per il replay storico del GOLD",
    )
    for phrase in phrases:
        assert broker_effect_reason(phrase) is None
        response = service.handle(_message(phrase, message_id=phrase))
        assert response["status"] == "QUEUED"
        _ordinary(service.queue.get(response["task_id"]))
    bare = (
        "analizza un possibile long su GOLD",
        "studia storicamente un ingresso buy",
        "calcola il prezzo di acquisto",
        "spiegami come funziona OrderSend",
    )
    for phrase in bare:
        assert broker_effect_reason(phrase) is None
        response = service.handle(_message(phrase, message_id=f"bare:{phrase}"))
        assert response["status"] != "BLOCKED"
        assert response["task_id"] is None


def test_explanation_does_not_hide_an_order(tmp_path):
    service = _service(tmp_path)
    text = "spiegami come funziona OrderSend e poi compra a mercato"
    assert broker_effect_reason(text) == "BROKER_OPEN"
    response = service.handle(_message(f"crea una task per {text}"))
    assert response["status"] == "BLOCKED"
    assert service.queue.list_all() == []


def test_unrecognized_paraphrase_gets_no_broker_capability(tmp_path):
    service = _service(tmp_path)
    text = "crea una task per valutare uno scenario rialzista sul GOLD"
    assert broker_effect_reason(text) is None
    response = service.handle(_message(text))
    assert response["status"] == "QUEUED"
    _ordinary(service.queue.get(response["task_id"]))


def test_metadata_broker_capability_cannot_be_attached(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message(
        "crea una task per analizzare il GOLD su H4",
        metadata={"financial_risk": "NONE", "work_type": "routine_summary",
                  "required_capabilities": ["order_execution"]},
    ))
    assert response["status"] == "BLOCKED"
    assert response["details"]["reason"] == "BROKER_CAPABILITY"
    assert service.queue.list_all() == []
    assert broker_capability_reason(["summaries", "unit_test_writing"]) is None
    assert broker_capability_reason(["order_execution"]) == "BROKER_CAPABILITY"


def test_coding_task_stays_authorized(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message("push the fix in server/jarvis_v1/service.py"))
    record = service.queue.get(response["task_id"])
    assert response["status"] == "WAITING_APPROVAL"
    joined = " ".join(record["manifest"]["required_capabilities"]).lower()
    for marker in _BROKER_CAPABILITY_MARKERS:
        assert marker not in joined
    assert record["action"] == "conversational_programming"


def test_non_executable_recommendation_is_not_copied_onto_the_task(monkeypatch, tmp_path):
    service = _service(tmp_path)
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_ENABLED", "true")
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_MODE", "ACTIVE")

    def fake_resolve(bound_service, message, timeout=None, opener=None):
        return {"ok": True, "latency_ms": 1, "output": {
            "intent": "TASK_REQUEST", "confidence": 0.99, "needs_clarification": False,
            "recommended_action": "riesamina le zone", "skill": "summaries",
            "referenced_task_id": None, "risk_level": "LOW", "reason_summary": "analisi",
        }}

    monkeypatch.setattr("jarvis_v1.ministral_router.resolve_intent_via_router", fake_resolve)
    response = service.handle(_message("crea una task per analizzare le zone del GOLD"))
    record = service.queue.get(response["task_id"])
    _ordinary(record)
    assert record["action"] != "riesamina le zone"


def test_router_skill_order_execution_is_blocked(monkeypatch, tmp_path):
    service = _service(tmp_path)
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_ENABLED", "true")
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_MODE", "ACTIVE")

    def fake_resolve(bound_service, message, timeout=None, opener=None):
        return {"ok": True, "latency_ms": 1, "output": {
            "intent": "TASK_REQUEST", "confidence": 0.99, "needs_clarification": False,
            "recommended_action": "riesamina le zone", "skill": "order_execution",
            "referenced_task_id": None, "risk_level": "LOW", "reason_summary": "analisi",
        }}

    monkeypatch.setattr("jarvis_v1.ministral_router.resolve_intent_via_router", fake_resolve)
    response = service.handle(_message("crea una task per analizzare le zone del GOLD"))
    assert response["status"] == "BLOCKED"
    assert response["details"]["reason"] == "BROKER_CAPABILITY"
    assert service.queue.list_all() == []


def test_schema_still_accepts_ordersend_and_runtime_rejects_it():
    from jarvis_v1 import ministral_router
    from orchestrator_v1.nxs_schema_validator import validate

    carried = {
        "intent": "COMMAND", "confidence": 0.99, "referenced_task_id": None,
        "needs_clarification": False, "risk_level": "LOW", "reason_summary": "testo",
        "recommended_action": "OrderSend",
    }
    assert validate(carried, ministral_router.OUTPUT_SCHEMA) == []
    assert broker_effect_reason(carried) == "BROKER_ORDER_FUNCTION"
    assert ministral_router.OUTPUT_SCHEMA["properties"]["recommended_action"]["type"] == [
        "string", "null"]


def test_floor_trading_block_is_not_an_idempotency_conflict(tmp_path):
    service = _service(tmp_path)
    floor = FloorWorkflowCoordinator(service.orchestrator)
    with pytest.raises(TradingActionBlocked, match="TRADING_ACTION_BLOCKED") as blocked:
        floor.submit(objective="long XAUUSD adesso", context={"note": "internal"},
                     created_by="jarvis:42")
    assert blocked.value.reason == "BROKER_OPEN"
    assert service.queue.list_all() == []
    floor.submit(objective="internal handoff", context={"note": "internal"},
                 created_by="jarvis:42", idempotency_key="b03r-conflict")
    with pytest.raises(AssertionError, match="different request") as conflict:
        floor.submit(objective="another handoff", context={"note": "internal"},
                     created_by="jarvis:42", idempotency_key="b03r-conflict")
    assert not isinstance(conflict.value, TradingActionBlocked)
    assert "TRADING_ACTION_BLOCKED" not in str(conflict.value)
