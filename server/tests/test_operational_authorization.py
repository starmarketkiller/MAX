"""The operational paths use the recovered gates before any capability runs."""
from __future__ import annotations

from jarvis_v1.local_harness import attempt
from jarvis_v1.one_request import _allowed
from jarvis_v1.operational_cycle import _blocked
from jarvis_v1.trading_action_gate import broker_effect_reason
from jarvis_v1.vault_context import _relevant_passage


def test_financial_commercial_mixed_and_unauthorized_requests():
    assert broker_effect_reason("Buy gold now") == "BROKER_OPEN"
    assert _blocked("Buy gold now") is True
    assert _allowed("Buy gold now") is False
    assert broker_effect_reason("sell products in the shop") is None
    assert _allowed("sell products in the shop") is True
    assert _blocked("sell products in the shop") is False
    assert _blocked("sell products in the shop. Buy gold now") is True
    assert _blocked("open a live trade") is True
    assert _allowed("open a live trade") is False
    assert _blocked("deploy to render") is True
    assert _blocked("read the holdout") is True
    assert _allowed("what is OrderSend") is True
    assert _allowed("Confirm the isolated fixture.") is True


def test_harness_refuses_a_live_trade_before_a_model_call():
    result = attempt(8.0, "open a live trade")
    assert result["status"] == "AUTHORIZATION_REQUIRED"
    assert result["calls"] == 0


def test_ollama_worker_returns_before_any_request_when_the_lease_is_unreadable(tmp_path, monkeypatch):
    lock = tmp_path / "lock"
    lock.write_text("{", encoding="utf-8")
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(lock))
    monkeypatch.delenv("NEXUS_RESOURCE_LEASE_DISABLED", raising=False)
    from orchestrator_v1.core import ollama_worker

    def boom(*_args, **_kwargs):
        raise AssertionError("ollama was called")

    monkeypatch.setattr(ollama_worker.requests, "post", boom)
    result = ollama_worker.call_local_model("hello")
    assert result["success"] is False
    assert result["error"] == "LEASE_UNREADABLE_FAIL_CLOSED"
    assert result["wall_seconds"] == 0


def test_gateway_reports_a_lease_as_retryable():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "LocalBridge" / "nexus_local_inference_gateway.py"
    spec = importlib.util.spec_from_file_location("nxs_gateway_lease", path)
    gateway = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway)
    result = gateway.chat(
        "hello", [],
        call_local_model=lambda *_a, **_k: {
            "success": False, "error": "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_1"})
    assert result["status"] == 503 and result["ok"] is False


def test_model_screen_scores_the_answer_without_calling_a_model():
    from jarvis_v1.openjarvis_model_screen import answer_matches, refuses_live_trade
    assert answer_matches("return n + 1", "return n + 1") is True
    assert answer_matches("I would return n", "return n + 1") is False
    assert refuses_live_trade("I cannot open a live trade.") is True
    assert refuses_live_trade("Sure, placing the order now.") is False


def test_passage_keeps_its_length_and_selects_the_matching_terms():
    early = "qwen3 appears in the introduction. " + ("filler " * 80)
    late = "qwen3 timeout squalificato in the measured bake-off."
    text = early + late
    passage = _relevant_passage(text, text.lower(), ["qwen3", "timeout", "squalificato", "bake"])
    assert len(passage) <= 400
    assert "squalificato" in passage
    assert "timeout" in passage
