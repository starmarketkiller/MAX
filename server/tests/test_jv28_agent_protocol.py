"""JV-28 protocol over the JV-27 queue. No real worker is started."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_v1.dispatch.agent_protocol import AgentProtocol, artifact_digest, build_message, workers_do_not_approve
from jarvis_v1.dispatch.desktop_adapter import DesktopDispatchAdapter


def running(tmp_path, task_id="TASK_PROTO"):
    desk = DesktopDispatchAdapter(tmp_path)
    desk.create_request(task_id, "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    desk.approve(task_id, explicit=True)
    record = desk.claim("worker-a")
    desk.queue.transition(task_id, "RUNNING")
    protocol = AgentProtocol(desk, {"worker-a": "verified:worker-a", "reviewer": "verified:reviewer"})
    fresh = desk.queue.get(task_id)
    return desk, protocol, fresh


def message(record, **updates):
    artifact = {"summary": "report sintetico"}
    token = (record.get("dispatch_claim") or {}).get("token") or "released"
    body = build_message(
        task_id=record["task_id"], execution_id=token,
        sender_id="worker-a", recipient="ledger", permissions=["synthetic_noop"],
        baseline="dbb5373", artifact=artifact, state="report", correlation_id="corr-1")
    body.update(updates)
    return body, artifact


def test_duplicate_late_lost_connection_and_missing_report(tmp_path):
    desk, protocol, record = running(tmp_path)
    body, artifact = message(record)
    assert protocol.deliver(body, connected=False, artifact=artifact)["reason"] == "connection_lost"
    assert desk.status(record["task_id"])["state"] == "RUNNING"
    first = protocol.deliver(body, connected=True, artifact=artifact)
    assert first["state"] == "COMPLETED"
    duplicate = protocol.deliver(body, connected=True, artifact=artifact)
    assert duplicate["reason"] == "duplicate"
    late, _artifact = message(desk.queue.get(record["task_id"]), correlation_id="corr-2")
    assert protocol.deliver(late, connected=True, artifact={"summary": "tardi"})["reason"] == "late_message"
    desk2, protocol2, record2 = running(tmp_path / "missing", "TASK_MISS")
    missing, artifact = message(record2, correlation_id="corr-m")
    assert protocol2.deliver(missing, connected=True, artifact=None)["reason"] == "missing_report"
    assert desk2.status("TASK_MISS")["state"] == "BLOCKED"


def test_rejected_review_conflict_restart_and_privilege(tmp_path):
    desk, protocol, record = running(tmp_path)
    rejected, _artifact = message(record, state="review_rejected", correlation_id="corr-r", sender_id="reviewer")
    result = protocol.deliver(rejected, connected=True, artifact={"summary": "no"})
    assert result["reason"] == "review_rejected"
    assert result["approved"] is False
    assert workers_do_not_approve(["worker-a", "worker-b"]) is False
    assert desk.status(record["task_id"])["state"] == "ESCALATION_REQUIRED"
    desk2, protocol2, record2 = running(tmp_path / "conflict", "TASK_CONFLICT")
    conflict, artifact = message(record2, execution_id="other-token", correlation_id="corr-c")
    assert protocol2.deliver(conflict, connected=True, artifact=artifact)["reason"] == "execution_conflict"
    desk3 = DesktopDispatchAdapter(tmp_path / "restart")
    desk3.create_request("TASK_RESTART", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    desk3.approve("TASK_RESTART", explicit=True)
    desk3.claim("worker-a")
    desk3.queue.transition("TASK_RESTART", "RUNNING")
    assert desk3.recover_uncertain("restart") == ["TASK_RESTART"]
    protocol3 = AgentProtocol(desk3, {"worker-a": "verified:worker-a"})
    body, artifact = message(desk3.queue.get("TASK_RESTART"), correlation_id="corr-z")
    assert protocol3.deliver(body, connected=True, artifact=artifact)["reason"] == "late_message"
    desk4, protocol4, record4 = running(tmp_path / "priv", "TASK_PRIV")
    raised, artifact = message(record4, permissions=["synthetic_noop", "read_vault"], correlation_id="corr-p")
    assert protocol4.deliver(raised, connected=True, artifact=artifact)["reason"] == "privilege_escalation"
    assert desk4.status("TASK_PRIV")["state"] == "RUNNING"
    forged, artifact = message(record4, verified=True, correlation_id="corr-f")
    assert protocol4.deliver(forged, connected=True, artifact=artifact)["reason"] == "sender_unverified"
    assert artifact_digest({"summary": "report sintetico"}) == message(record4)[0]["artifact_digest"]
