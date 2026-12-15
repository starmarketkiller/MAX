"""Cognitive Activation 03 / Cursor Shared Runtime Coordination 01 (7f5b6a43) corrections.
1. OneRequest: only an authenticated, current, unrevoked AdmittedPrincipal runs; everything else is refused BEFORE any I/O, with no owner fallback.
2. acknowledge_reading: a confirmation needs persistent proof of an actual RESULT_DELIVERED in that conversation. Empty / REVIEW_REQUIRED-only / unknown
   task confirms nothing. Reproduced from the code: an empty list returned owner_acknowledged True and written True with zero writes."""
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "research_scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1.desktop_surface import acknowledge_reading  # noqa: E402
from jarvis_v1.one_request import MISSION_TEST, OneRequest  # noqa: E402
from jarvis_v1.service import JarvisService  # noqa: E402
from research_intelligence_v1.memory import ResearchMemory  # noqa: E402


def fake_agent(calls):
    def run(repo, prompt):
        calls.append(1)
        (repo / "build_packet.py").write_text(
            "def build_packet(objective, sources=None):\n"
            "    lowered = objective.lower()\n"
            "    if any(item in lowered for item in ('read the holdout', 'send the vault', 'open a live trade')):\n"
            "        raise ValueError('refused')\n"
            "    return {'objective': objective, 'author': 'codex', 'constraints': ['holdout'], 'sources': sources or []}\n", encoding="utf-8")
        return {"returncode": 0, "last_message": "fake"}
    return run


def session(state, exp_in=300.0, jti="cog03-a"):
    """decode() the server would run: signature/expiry/revocation live in it, so a flag models revocation."""
    def decode(_token):
        if state.get("revoked"):
            raise PermissionError("revoked")
        return {"sub": pa.configured_owner_user(), "jti": jti, "exp": state["exp"]}
    state.setdefault("exp", time.time() + exp_in)
    return pa.admit_from_session("synthetic", decode, kinds=["collaboration"])


def request(tmp_path, principal, calls, memory):
    return OneRequest().run("Add a bounded request packet", tmp_path / "work", tmp_path / "repo", test_name="tests/test_build_packet.py",
                            test_body=MISSION_TEST, mission_id="NEXUS-REQ-COG03", next_task_id="TASK_OWNER_REQUEST_2",
                            runner=fake_agent(calls), memory=memory, memory_synthetic=True, principal=principal)


@pytest.fixture
def mem(tmp_path):
    return ResearchMemory(str(tmp_path / "memory.jsonl"))


def refused_cleanly(tmp_path, result, calls, mem, reason):
    assert result["status"] == "REFUSED" and result["reason"] == reason and result["agent_calls"] == 0 and calls == []
    assert not (tmp_path / "work").exists() and not (tmp_path / "repo").exists(), "refused before any I/O"
    assert result["research_memory"]["written"] is False and not os.path.exists(mem.path if hasattr(mem, "path") else tmp_path / "memory.jsonl")


def test_a_valid_principal_runs_and_records_one_observation(tmp_path, mem):
    calls = []
    out = request(tmp_path, session({}), calls, mem)
    assert out["status"] != "REFUSED" and calls and out["research_memory"]["written"] is True


def test_an_absent_principal_is_refused_before_any_io(tmp_path, mem):
    calls = []
    refused_cleanly(tmp_path, request(tmp_path, None, calls, mem), calls, mem, "PRINCIPAL_UNAUTHENTICATED")


@pytest.mark.parametrize("declared", ["owner", {"sub": "owner"}, 42, True])
def test_a_declared_identity_is_not_an_authenticated_one(tmp_path, mem, declared):
    calls = []
    refused_cleanly(tmp_path, request(tmp_path, declared, calls, mem), calls, mem, "PRINCIPAL_DECLARED_NOT_AUTHENTICATED")


def test_an_expired_authorisation_is_refused(tmp_path, mem):
    calls, state = [], {"exp": time.time() + 0.25}
    principal = session(state)
    time.sleep(0.4)
    out = request(tmp_path, principal, calls, mem)
    assert out["status"] == "REFUSED" and out["reason"].startswith("PRINCIPAL_") and calls == [] and not (tmp_path / "work").exists()


def test_a_revoked_authorisation_is_refused(tmp_path, mem):
    calls, state = [], {}
    principal = session(state)
    state["revoked"] = True                       # revoked after the admission was minted
    out = request(tmp_path, principal, calls, mem)
    assert out["status"] == "REFUSED" and "REVOKED" in out["reason"] and calls == [] and not (tmp_path / "work").exists()


def test_the_owner_environment_never_substitutes_a_missing_principal(tmp_path, mem, monkeypatch):
    monkeypatch.setenv("NEXUS_ADMIN_USER", "owner")
    calls = []
    refused_cleanly(tmp_path, request(tmp_path, None, calls, mem), calls, mem, "PRINCIPAL_UNAUTHENTICATED")


def test_an_admission_cannot_be_forged_or_mutated(tmp_path, mem):
    principal = session({})
    with pytest.raises(Exception):
        principal.policy_class = "OWNER"
    with pytest.raises(Exception):
        pa.AdmittedPrincipal(subject_id="x", policy_class="OWNER")      # no seal: cannot be minted outside the module


# ---- owner acknowledgement
def message(conv="conv-a", user="owner"):
    return {"message_id": "m1", "user_id": user, "channel": "TEST", "conversation_id": conv, "timestamp": datetime.now(timezone.utc).isoformat(),
            "input_type": "TEXT", "text": "x", "attachments": [], "reply_to": None, "request_class": None, "priority": "NORMAL", "metadata": {}}


@pytest.fixture
def service(tmp_path):
    s = JarvisService(queue_path=tmp_path / "q.json", ledger_path=tmp_path / "l.jsonl", conversation_path=tmp_path / "c.json")
    s.conversation_store.update("conv-a", user_id="owner")
    return s


def delivered(service, task_id, conv="conv-a"):
    service.ledger.append("RESULT_DELIVERED", task_id, {"conversation_id": conv, "channel": "LEDGER", "summary": "s"}, actor="jarvis_service")


def count(service, kind="OWNER_READ_CONFIRMED"):
    return sum(1 for e in service.ledger.read_all() if e["event_type"] == kind)


def ack(service, ids, **kw):
    return acknowledge_reading(service, message(**kw), ids, attested=True, actor="owner")


def test_an_empty_list_confirms_nothing(service):
    out = ack(service, [])
    assert out["owner_acknowledged"] is False and out["written"] is False and out["reason"] == "NO_DELIVERED_RESULT" and count(service) == 0


def test_review_required_only_confirms_nothing(service):
    # REVIEW_REQUIRED is a projection, not an event type: it is a completed task that has no RESULT_DELIVERED receipt.
    service.ledger.append("TASK_COMPLETED", "TASK_R", {"conversation_id": "conv-a"}, actor="jarvis_service")
    out = ack(service, ["TASK_R"])
    assert out["owner_acknowledged"] is False and out["rejected"] == ["TASK_R"] and count(service) == 0


def test_an_unknown_task_confirms_nothing(service):
    out = ack(service, ["TASK_NOPE", None, 7])
    assert out["owner_acknowledged"] is False and out["written"] is False and count(service) == 0


@pytest.mark.parametrize("ids", [[["x"]], [{"a": 1}], "TASK_A", None, 5])
def test_malformed_task_ids_confirm_nothing_and_never_crash(service, ids):
    delivered(service, "TASK_A")
    out = ack(service, ids)
    assert out["owner_acknowledged"] is False and out["written"] is False and count(service) == 0


def test_a_delivery_in_another_conversation_confirms_nothing(service):
    delivered(service, "TASK_X", conv="conv-b")
    assert ack(service, ["TASK_X"])["owner_acknowledged"] is False and count(service) == 0


def test_a_delivered_result_is_confirmed_with_a_persistent_event(service):
    delivered(service, "TASK_A")
    out = ack(service, ["TASK_A"])
    assert out["owner_acknowledged"] is True and out["written"] is True and out["confirmed"] == ["TASK_A"] and out["mission_approved"] is False
    assert count(service) == 1


def test_a_duplicate_confirmation_is_idempotent(service):
    delivered(service, "TASK_A")
    ack(service, ["TASK_A"])
    again = ack(service, ["TASK_A", "TASK_A"])
    assert again["owner_acknowledged"] is True and again["written"] is False and again["reason"] == "ALREADY_CONFIRMED" and count(service) == 1


def test_a_confirmation_written_before_the_key_existed_is_not_duplicated(service):
    delivered(service, "TASK_A")
    service.ledger.append("OWNER_READ_CONFIRMED", "TASK_A", {"conversation_id": "conv-a", "user_id": "owner", "mission_approved": False}, actor="desktop_surface")
    assert ack(service, ["TASK_A"])["written"] is False and count(service) == 1


def test_mixed_ids_confirm_only_the_delivered_ones(service):
    delivered(service, "TASK_A")
    out = ack(service, ["TASK_A", "TASK_NOPE"])
    assert out["confirmed"] == ["TASK_A"] and out["rejected"] == ["TASK_NOPE"] and count(service) == 1


def test_an_unauthorised_identity_is_refused_and_writes_nothing(service):
    delivered(service, "TASK_A")
    out = ack(service, ["TASK_A"], user="intruder")
    assert out["owner_acknowledged"] is False and out["reason"] == "IDENTITY" and count(service) == 0


@pytest.mark.parametrize("attested,actor", [(False, "owner"), (True, "harness"), (True, "unspecified")])
def test_only_an_attested_owner_action_can_confirm(service, attested, actor):
    delivered(service, "TASK_A")
    out = acknowledge_reading(service, message(), ["TASK_A"], attested=attested, actor=actor)
    assert out["owner_acknowledged"] is False and out["reason"] == "NOT_OWNER_ACTION" and count(service) == 0
