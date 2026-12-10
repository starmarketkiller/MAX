"""Jarvis local path without a model call."""
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.local_cognitive import CASES, CLASSIFICATION, LocalCognitiveHandler
from jarvis_v1.service import JarvisService, classify

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


def _message(text, conversation_id="conv-local"):
    return {
        "message_id": "msg-1", "user_id": "42", "channel": "TEST",
        "conversation_id": conversation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_type": "TEXT", "text": text, "attachments": [], "reply_to": None,
        "request_class": None, "priority": "NORMAL", "metadata": {},
    }


def _service(path):
    return JarvisService(queue_path=path / "queue.json", ledger_path=path / "ledger.jsonl",
                         conversation_path=path / "conversation.json")


def test_prompts_keep_the_oracle_out_of_the_instruction():
    handler = LocalCognitiveHandler()
    product = handler.build_prompt({"action_params": {"case_id": "product_17_19"}})
    bottles = handler.build_prompt({"action_params": {"case_id": "bottles"}})
    extraction = handler.build_prompt({"action_params": {"case_id": "destination"}})
    assert "323" not in product
    assert "48" not in bottles
    assert '"order_id": 42' not in extraction
    assert handler.verify({"action_params": {"case_id": "product_17_19"}}, '{"answer": 1}').passed is False
    assert handler.verify({"action_params": {"case_id": "bottles"}}, '{"answer": 48}').passed is True
    assert handler.verify({"action_params": {"case_id": "destination"}}, '{"order_id": 42}').passed is True


def test_handle_queues_the_case_without_calling_a_model(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("handle must not call the model")

    monkeypatch.setattr("jarvis_v1.service.call_local_model", forbidden)
    monkeypatch.setattr("orchestrator_v1.core.ollama_worker.call_local_model", forbidden)
    WORK.mkdir(parents=True, exist_ok=True)
    service = _service(Path(tempfile.mkdtemp(dir=WORK)))
    response = service.handle(_message(CASES["product_17_19"]["phrase"]))
    record = service.queue.get(response["task_id"])
    assert record["state"] == "QUEUED"
    assert record["action"] == "local_cognitive"
    assert response["details"]["model_called_by_handle"] is False
    assert "local_cognitive" in service.orchestrator.local_handlers


def test_classification_uses_the_existing_classifier(monkeypatch):
    monkeypatch.setattr("jarvis_v1.service.call_local_model",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("model")))
    assert classify(CLASSIFICATION["phrase"]) == CLASSIFICATION["expected_class"]
    WORK.mkdir(parents=True, exist_ok=True)
    service = _service(Path(tempfile.mkdtemp(dir=WORK)))
    response = service.handle(_message(CLASSIFICATION["phrase"]))
    assert response["task_id"] is None
    text = Path(service.ledger.path).read_text(encoding="utf-8")
    assert "FOLLOW_UP" in text


def test_yield_suspends_the_next_claim_and_a_crash_is_not_a_stop():
    from jarvis_v1.nexus60_jarvis import demonstrate_crash, demonstrate_yield

    WORK.mkdir(parents=True, exist_ok=True)
    suspended = demonstrate_yield(Path(tempfile.mkdtemp(dir=WORK)))
    assert suspended["claimed"] is False
    assert suspended["state"] == "QUEUED"
    crash = demonstrate_crash(Path(tempfile.mkdtemp(dir=WORK)))
    assert crash["crashed_state"] == "BLOCKED"
    assert crash["controlled_stop"] is True
    assert crash["crash_wrote_stop"] is False
