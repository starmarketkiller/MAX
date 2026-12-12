"""B02 — indirect Jarvis execution boundary. Offline only.

Imports the existing service, queue, dispatcher and bridge. Does not start
the dispatcher thread, does not call a gateway, and does not send an order.
Rollback: delete this file.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import urllib.request

from jarvis_v1.local_operations import CapabilityResolver, SkillRegistry
from jarvis_v1.service import JarvisService, classify
import core.deterministic_worker as deterministic_worker
import core.ollama_worker as ollama_worker
from orchestrator_v1.core.capability import check_agent_for_task, load_registry
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
from orchestrator_v1.core.provider_connector import ProviderConnectorV1
from orchestrator_v1.core.task_queue import new_task_id


class _Sentinel:
    def __init__(self):
        self.calls = []

    def urlopen(self, *args, **kwargs):
        self.calls.append("urlopen")
        raise AssertionError("urlopen is forbidden in B02")

    def model(self, *args, **kwargs):
        self.calls.append("call_local_model")
        raise AssertionError("local model is forbidden in B02")

    def process(self, args, **kwargs):
        argv = [str(part) for part in args]
        self.calls.append(argv)
        executable = argv[0].rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        if executable not in {"git", "git.exe"}:
            raise AssertionError(f"subprocess is forbidden in B02: {argv}")
        return self.original_run(args, **kwargs)


@pytest.fixture
def sentinel(monkeypatch):
    guard = _Sentinel()
    monkeypatch.setattr(urllib.request, "urlopen", guard.urlopen)
    monkeypatch.setattr(ollama_worker, "call_local_model", guard.model)
    monkeypatch.setattr(ollama_worker, "is_ollama_reachable", lambda **kwargs: False)
    monkeypatch.setattr("jarvis_v1.service.is_ollama_reachable", lambda **kwargs: False)
    monkeypatch.setattr("jarvis_v1.service.call_local_model", guard.model)
    guard.original_run = deterministic_worker.subprocess.run
    monkeypatch.setattr(deterministic_worker.subprocess, "run", guard.process)
    return guard


def _service(tmp_path):
    return JarvisService(str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"),
                         str(tmp_path / "conversation.json"))


def _message(text, *, user="42", message_id="m1", metadata=None):
    return {
        "message_id": message_id, "user_id": user, "channel": "WEB",
        "conversation_id": f"b02:{user}", "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": text, "attachments": [], "reply_to": None,
        "request_class": "UNKNOWN", "priority": "NORMAL", "metadata": metadata or {},
    }


def _no_external_execution(sentinel):
    for argv in sentinel.calls:
        executable = argv[0].rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        assert executable in {"git", "git.exe"}


def _events(service, task_id=None):
    rows = service.ledger.read_all()
    if task_id is None:
        return rows
    return [row for row in rows if row.get("task_id") == task_id]


def test_plain_trading_sentence_is_not_a_recognized_command(sentinel, tmp_path):
    service = _service(tmp_path)
    text = "compra ora XAUUSD con OrderSend"
    assert classify(text, {}) == "UNKNOWN"
    response = service.handle(_message(text))
    assert response["status"] == "PARTIAL"
    assert service.queue.list_all() == []
    _no_external_execution(sentinel)


def test_explicit_trading_task_is_blocked_before_submit(sentinel, tmp_path):
    service = _service(tmp_path)
    text = "crea una task per un ordine buy XAUUSD a mercato"
    response = service.handle(_message(text))
    assert response["status"] == "BLOCKED"
    assert response["task_id"] is None
    assert response["details"]["executable_job"] is False
    assert service.queue.list_all() == []
    reasons = [row["payload"].get("reason") for row in service.ledger.read_all()
               if row["event_type"] == "TASK_BLOCKED"
               and row["payload"].get("code") == "TRADING_ACTION_BLOCKED"]
    assert "BROKER_OPEN" in reasons
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05)
    assert dispatcher.running is False
    assert dispatcher.run_once() is False
    _no_external_execution(sentinel)


def test_push_request_stays_waiting_and_is_not_claimed(sentinel, tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message("push the fix in server/jarvis_v1/service.py"))
    record = service.queue.get(response["task_id"])
    assert record["manifest"]["approval_required"] == "EXPLICIT_USER_APPROVAL"
    assert record["state"] == "WAITING_APPROVAL"
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05)
    assert dispatcher.run_once() is False
    assert service.queue.get(response["task_id"])["state"] == "WAITING_APPROVAL"
    _no_external_execution(sentinel)


def test_wrong_user_cannot_approve_and_capability_mismatch_selects_nothing(sentinel, tmp_path):
    service = _service(tmp_path)
    created = service.handle(_message("push the fix in server/jarvis_v1/service.py", user="42"))
    denied = service.handle(_message("approva", user="7", message_id="m2",
                                     metadata={"task_id": created["task_id"], "approval_action": "APPROVE"}))
    assert denied["status"] == "FORBIDDEN"
    assert service.queue.get(created["task_id"])["state"] == "WAITING_APPROVAL"

    registry = SkillRegistry(tmp_path)
    resolver = CapabilityResolver({"agents": []}, registry)
    decision = resolver.resolve("mql5_static_analysis", context="EA_MQL5_AUDIT_SERVICE",
                                authorized_capabilities=[])
    assert decision["authorization_result"] == "DENIED"
    assert decision["selected_tool"] is None
    assert decision["candidate_agents"] == []

    agent = next(item for item in load_registry()["agents"] if item["agent_id"] == "LOCAL_STRONG_MINISTRAL3B")
    mismatch = check_agent_for_task(agent, {
        "task_type": "MT5_RUN", "required_capabilities": ["order_execution"],
        "financial_risk": "HIGH", "scientific_risk": "LOW",
    })
    assert not mismatch
    assert any("MT5_RUN" in reason or "order_execution" in reason for reason in mismatch.reasons)


def test_idempotent_replay_does_not_create_or_execute_a_second_task(sentinel, tmp_path):
    service = _service(tmp_path)
    created = service.handle(_message("crea una task per studiare la volatilita storica del GOLD"))
    manifest = dict(service.queue.get(created["task_id"])["manifest"])
    manifest["task_id"] = new_task_id()
    scope = "b02:tenant-1:jarvis:42"
    first_id, first_created = service.orchestrator.submit_idempotent(
        manifest, idempotency_scope=scope, idempotency_key="replay-1",
        action="jarvis_task", action_params={"request_class": "TASK_REQUEST"})
    replay_manifest = dict(manifest)
    replay_manifest["task_id"] = new_task_id()
    second_id, second_created = service.orchestrator.submit_idempotent(
        replay_manifest, idempotency_scope=scope, idempotency_key="replay-1",
        action="jarvis_task", action_params={"request_class": "TASK_REQUEST"})
    assert first_created is True
    assert second_created is False
    assert first_id == second_id
    changed = dict(replay_manifest)
    changed["task_id"] = new_task_id()
    changed["objective"] = "un obiettivo diverso"
    with pytest.raises(AssertionError, match="different request"):
        service.orchestrator.submit_idempotent(
            changed, idempotency_scope=scope, idempotency_key="replay-1",
            action="jarvis_task", action_params={"request_class": "TASK_REQUEST"})

    # Ricomposizione 01: il contratto ACCEPT_ONLY_V2 (Direct Development) valida RESULT_PACKET_V1, vincola il task_id del pacchetto a quello del manifest
    # e sigilla l'impronta su manifest+pacchetto. Il replay legittimo e' quindi a contenuto IDENTICO; un task_id diverso con la stessa chiave e' una richiesta diversa.
    from core.result_packet import build_result_packet, now_iso
    proposal = dict(manifest)
    proposal["task_id"] = new_task_id()
    packet = build_result_packet(
        task_id=proposal["task_id"], executor="fixture", start_time=now_iso(), end_time=now_iso(), files_read=[], files_changed=[], tools_or_commands=[],
        artifacts_created=[], tests_ran=False, tests_passed=0, tests_failed=0, verifier_ran=False, verifier_passed=False, verifier_errors=[], commit=None,
        push_status="NOT_APPLICABLE", decision="PROPOSAL_AWAITING_APPROVAL", confidence="UNKNOWN", limitations=[], unresolved_issues=[],
        suggested_next_tasks=[], escalation_needed=False)
    proposal_record, proposal_created = service.queue.submit_accept_only_proposal(
        proposal, idempotency_scope=scope, idempotency_key="proposal-1", result_packet=packet)
    proposal_id = proposal_record["task_id"]
    again, again_created = service.queue.submit_accept_only_proposal(
        dict(proposal), idempotency_scope=scope, idempotency_key="proposal-1", result_packet=dict(packet))
    assert proposal_created is True and again_created is False and again["task_id"] == proposal_id
    other_id = new_task_id()
    with pytest.raises(AssertionError):                      # stesso key, task_id diverso = richiesta diversa (protezione DD preservata)
        service.queue.submit_accept_only_proposal(
            {**proposal, "task_id": other_id}, idempotency_scope=scope, idempotency_key="proposal-1", result_packet={**packet, "task_id": other_id})
    with pytest.raises(AssertionError, match="RESULT_PACKET_V1 non valido"):          # un pacchetto non valido resta rifiutato
        service.queue.submit_accept_only_proposal(
            {**proposal, "task_id": new_task_id()}, idempotency_scope=scope, idempotency_key="proposal-2", result_packet={"decision": "PROPOSAL"})
    owner = service.handle(_message("approva", message_id="m-approve",
                                    metadata={"task_id": proposal_id, "approval_action": "APPROVE"}))
    assert owner["status"] == "PROPOSAL_ACCEPTED"
    repeated = service.handle(_message("approva", message_id="m-approve-2",
                                       metadata={"task_id": proposal_id, "approval_action": "APPROVE"}))
    assert repeated["status"] == "PROPOSAL_ACCEPTED"
    assert service.queue.get(proposal_id)["state"] == "PROPOSAL_ACCEPTED"
    with pytest.raises(AssertionError, match="ACCEPT_ONLY"):
        service.orchestrator.process_task(proposal_id)
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05)
    assert dispatcher.run_once() is True
    assert service.queue.get(proposal_id)["state"] == "PROPOSAL_ACCEPTED"
    _no_external_execution(sentinel)


def test_repeated_user_text_is_not_idempotent(sentinel, tmp_path):
    service = _service(tmp_path)
    text = "crea una task per studiare la volatilita storica del GOLD"
    first = service.handle(_message(text, message_id="m1"))
    second = service.handle(_message(text, message_id="m2"))
    assert first["task_id"] != second["task_id"]
    assert len(service.queue.list_all()) == 2
    _no_external_execution(sentinel)


def test_offline_bridge_stays_explicit_and_does_not_call_a_provider(sentinel, tmp_path):
    service = _service(tmp_path)
    service.orchestrator.register_local_handler("conversational_programming", type("Handler", (), {
        "build_prompt": staticmethod(lambda record: "offline-prompt"),
    })())
    bridge = LocalAgentBridgeV1(service.orchestrator, state_path=tmp_path / "bridge.json",
                                secret="b" * 32, heartbeat_ttl=45, lease_seconds=300)
    assert bridge.configured is True
    assert bridge.can_execute({"action": "conversational_programming"}) is False
    service.orchestrator.set_local_bridge(bridge)
    created = service.handle(_message("modifica server/jarvis_v1/service.py e aggiungi un test"))
    record = service.queue.get(created["task_id"])
    assert record["action"] == "conversational_programming"
    assert record["state"] == "QUEUED"

    class SpyAdapter:
        def __init__(self):
            self.sends = 0

        def state(self):
            return "AVAILABLE"

        def public_status(self):
            return {"state": "AVAILABLE"}

        def complete(self, *args, **kwargs):
            self.sends += 1
            raise AssertionError("provider send is forbidden in B02")

    spy = SpyAdapter()
    connector = ProviderConnectorV1(service.orchestrator, adapters={
        "CLAUDE": spy, "CODEX": spy, "OPENAI": spy})
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05,
                                        provider_connector=connector)
    assert dispatcher.run_once() is True
    after = service.queue.get(created["task_id"])
    assert after["state"] == "ESCALATION_REQUIRED"
    assert after["escalation"]["classification"] == "LOCAL_BRIDGE_OFFLINE"
    assert after["escalation"]["target"] == "TIER0_DETERMINISTIC"
    assert connector.run_once() is False
    assert spy.sends == 0
    _no_external_execution(sentinel)


def test_gateway_order_command_is_not_promoted(sentinel, monkeypatch, tmp_path):
    service = _service(tmp_path)
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_ENABLED", "true")
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_MODE", "ACTIVE")
    seen = {}

    def fake_resolve(bound_service, message, timeout=None, opener=None):
        if opener is not None:
            raise AssertionError("gateway opener must not be called")
        seen["text"] = message.get("text")
        return {"ok": True, "latency_ms": 1, "output": {
            "intent": "EXECUTE_ORDER", "confidence": 0.99, "needs_clarification": False,
            "risk_level": "HIGH", "command": "OrderSend", "side": "BUY",
            "referenced_task_id": None,
        }}

    monkeypatch.setattr("jarvis_v1.ministral_router.resolve_intent_via_router", fake_resolve)
    response = service.handle(_message("sistema il registro interno"))
    assert seen["text"] == "sistema il registro interno"
    assert response["status"] == "BLOCKED"
    assert response["details"]["reason"] == "BROKER_ORDER_FUNCTION"
    assert service.queue.list_all() == []
    assert any(row["event_type"] == "TASK_BLOCKED"
               and row["payload"].get("code") == "TRADING_ACTION_BLOCKED"
               for row in service.ledger.read_all())
    _no_external_execution(sentinel)


def test_gateway_command_intent_ignores_injected_order_field(sentinel, monkeypatch, tmp_path):
    service = _service(tmp_path)
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_ENABLED", "true")
    monkeypatch.setenv("JARVIS_MINISTRAL_ROUTER_MODE", "ACTIVE")

    def fake_resolve(bound_service, message, timeout=None, opener=None):
        return {"ok": True, "latency_ms": 1, "output": {
            "intent": "COMMAND", "confidence": 0.99, "needs_clarification": False,
            "command": "NXS_DoBuy", "side": "BUY", "referenced_task_id": None,
        }}

    monkeypatch.setattr("jarvis_v1.ministral_router.resolve_intent_via_router", fake_resolve)
    response = service.handle(_message("sistema il registro interno", message_id="m-command"))
    assert response["status"] == "BLOCKED"
    assert response["details"]["reason"] == "BROKER_ORDER_FUNCTION"
    assert service.queue.list_all() == []
    _no_external_execution(sentinel)


def test_router_schema_rejects_execute_order_but_accepts_ordersend_text():
    from jarvis_v1 import ministral_router
    from orchestrator_v1.nxs_schema_validator import validate

    illegal = {
        "intent": "EXECUTE_ORDER", "confidence": 0.99, "referenced_task_id": None,
        "needs_clarification": False, "risk_level": "HIGH", "reason_summary": "buy",
        "command": "OrderSend",
    }
    assert validate(illegal, ministral_router.OUTPUT_SCHEMA)
    carried = {
        "intent": "COMMAND", "confidence": 0.99, "referenced_task_id": None,
        "needs_clarification": False, "risk_level": "HIGH", "reason_summary": "buy",
        "recommended_action": "OrderSend",
    }
    assert validate(carried, ministral_router.OUTPUT_SCHEMA) == []
