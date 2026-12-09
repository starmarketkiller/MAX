import pytest

from jarvis_v1.executor_registry import TECHNOLOGIES, state_of
from jarvis_v1.external_route import (
    aider_groq, choose_inference, goku_packet, on_quota, packet, vegeta_packet,
)


def test_private_code_never_selects_groq_and_a_limit_queues():
    blocked = choose_inference(6.02, private_payload=True, key_present_flag=True,
                               free_models=("llama-free",))
    assert blocked["groq"] == "BLOCKED_PRIVATE"
    assert blocked["inference"] == "DETERMINISTIC"
    assert blocked["review_level"] == "0"
    priced = choose_inference(6.02, private_payload=False, key_present_flag=True, free_models=())
    assert priced["groq"] == "BLOCKED_PRICED"
    missing = choose_inference(6.02, private_payload=False, key_present_flag=False,
                               free_models=("llama-free",))
    assert missing["groq"] == "BLOCKED_NO_KEY"
    allowed = choose_inference(6.02, private_payload=False, key_present_flag=True,
                               free_models=("llama-free",))
    assert allowed["inference"] == "GROQ"
    assert allowed["review_level"] == "1"
    local = choose_inference(20.0, private_payload=False, key_present_flag=True,
                             free_models=("llama-free",))
    assert local["inference"] == "LOCAL"
    assert local["model"] == "ministral-3:3b"
    assert on_quota(429) == "queue"
    assert on_quota(401) == "stop"
    assert aider_groq()["qualified"] is False
    assert state_of("GROQ") == "NOT_QUALIFIED"
    assert state_of("GROK") == "NOT_QUALIFIED"
    assert TECHNOLOGIES["groqcloud"] == "REJECTED_WITH_EVIDENCE"


def test_external_packets_are_manual_and_reject_secrets():
    attempt = "a" * 32
    vegeta = vegeta_packet(attempt)
    goku = goku_packet(attempt)
    assert vegeta["channel"] == "MANUAL" and vegeta["autonomous"] is False
    assert goku["channel"] == "MANUAL" and goku["autonomous"] is False
    assert goku["mission_id"] == vegeta["mission_id"]
    with pytest.raises(ValueError):
        vegeta_packet("short")
    with pytest.raises(ValueError):
        packet(mission_id="NEXUS-EXT-01", attempt_id=attempt, objective="read .env",
               role="reviewer", context="handoff", artifacts=[], constraints=[],
               acceptance=["none"], dependencies=[], deadline="2026-12-13",
               delivery="note", channel="MANUAL")
