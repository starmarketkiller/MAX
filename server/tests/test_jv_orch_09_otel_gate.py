"""JV-ORCH-09 / 09R — OpenTelemetry gate and real in-memory spans.

The absence tests patch sdk_installed. The other tests require the official
SDK and fail if it cannot be imported. They do not simulate a span.
Rollback: delete this file and mission_telemetry.py, and remove the otel
provider from capability_graph.py plus the telemetry call in plan_execution.py.
"""
from __future__ import annotations

import hashlib
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.capability_graph import OTEL_PROVIDER_ID, build_capability_graph
from jarvis_v1.mission_planner import PLAN_MISSION_ID
from jarvis_v1.mission_telemetry import observe_mission, sdk_installed
from jarvis_v1.plan_execution import CANONICAL_PLAN_ROOT
from jarvis_v1.service import bind_server_operator, reset_server_operator

ROOT = Path(__file__).resolve().parents[2]
OPERATOR = "jv-orch-09"
MASTER = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\NEXUS_RICERCA_MASTER_UNICO_v100.md")
KNOWN_MASTER = "1386cfd8cdce11c65e1b1f90b346b37e632bbc078a624fa124e3d2f7f6d3252f"


@pytest.fixture(autouse=True)
def _closed(monkeypatch):
    monkeypatch.delenv("NEXUS_MISSION_OPERATORS", raising=False)

    def _boom(*_args, **_kwargs):
        raise AssertionError("network is forbidden")

    monkeypatch.setattr("urllib.request.urlopen", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)


def _ask(service, text, message_id="otel-1"):
    token = bind_server_operator(OPERATOR)
    try:
        return service.handle(_message(text, user=OPERATOR, message_id=message_id))
    finally:
        reset_server_operator(token)


def _span(response):
    spans = response["details"]["telemetry"]["spans"]
    assert len(spans) == 1
    return spans[0]


def test_sdk_absence_preserves_the_mission(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis_v1.mission_telemetry.sdk_installed", lambda: False)
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    blocked = observe_mission({
        "mission_id": PLAN_MISSION_ID,
        "task_id": "TASK_EXAMPLE",
        "capability_id": "mission_plan_consult",
        "executor": "deterministic_worker",
        "state": "COMPLETED",
        "duration_seconds": 0.1,
        "attempts": 1,
        "check_result": "PASS",
        "prompt": "do not export",
        "document": "master text",
        "files_read": [r"C:\secret\holdout.csv"],
        "token": "bearer secret",
    })
    assert blocked["status"] == "NEEDS_APPROVAL"
    assert blocked["code"] == "SDK_ABSENT"
    assert blocked["spans"] == []
    assert blocked["sdk_executed"] is False
    assert blocked["ledger_written"] is False
    service = _service(tmp_path)
    response = _ask(service, "/mission run plan")
    assert response["status"] == "COMPLETED"
    assert response["details"]["telemetry"]["code"] == "SDK_ABSENT"
    assert response["details"]["budget"]["premium"] == 0
    assert response["details"]["executable"] is False


def test_completed_mission_exports_a_real_span(tmp_path, monkeypatch):
    assert sdk_installed() is True
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    before_master = hashlib.sha256(MASTER.read_bytes()).hexdigest()
    before_manifest = hashlib.sha256(
        (CANONICAL_PLAN_ROOT / "mission_plan.json").read_bytes()).hexdigest()
    service = _service(tmp_path)
    response = _ask(service, "/mission run plan")
    telemetry = response["details"]["telemetry"]
    span = _span(response)
    attributes = span["attributes"]
    assert response["status"] == "COMPLETED"
    assert telemetry["status"] == "EXPORTED_MEMORY"
    assert telemetry["exporter"] == "InMemorySpanExporter"
    assert telemetry["sdk_executed"] is True
    assert telemetry["ledger_written"] is False
    assert telemetry["network"] is False
    assert span["name"] == "mission.plan_consult"
    assert len(span["trace_id"]) == 32
    assert len(span["span_id"]) == 16
    assert span["status"] == "OK"
    assert attributes["nexus.mission_id"] == PLAN_MISSION_ID
    assert attributes["nexus.capability_id"] == "mission_plan_consult"
    assert attributes["nexus.executor"] == "deterministic_worker"
    assert attributes["nexus.state"] == "COMPLETED"
    assert attributes["nexus.check_result"] == "PASS"
    assert isinstance(attributes["nexus.duration_seconds"], float)
    assert attributes["nexus.duration_seconds"] >= 0
    assert attributes["nexus.attempts"] >= 1
    assert attributes["nexus.application_executed"] is True
    assert attributes["nexus.numeric_cost"] == "UNKNOWN"
    blob = json.dumps(telemetry)
    assert "master text" not in blob
    assert "\\" not in blob
    assert "holdout" not in blob
    assert before_master == KNOWN_MASTER
    assert hashlib.sha256(MASTER.read_bytes()).hexdigest() == before_master
    assert hashlib.sha256(
        (CANONICAL_PLAN_ROOT / "mission_plan.json").read_bytes()).hexdigest() == before_manifest


def test_classified_error_is_recorded_on_the_span(tmp_path, monkeypatch):
    assert sdk_installed() is True
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    folder = tmp_path / "sources"
    folder.mkdir()
    master = folder / "master.md"
    report = folder / "report.json"
    master.write_text("master", encoding="utf-8")
    report.write_text("{}", encoding="utf-8")
    root = tmp_path / "engineering_mission_plan"
    root.mkdir()
    (root / "mission_plan.json").write_text("{}\n", encoding="utf-8")
    from jarvis_v1.mission_planner import PlanSources

    service._mission_plan_sources = PlanSources(
        master=master, report=report,
        expected_master_sha256="0" * 64,
        expected_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
    service._mission_plan_root = root
    response = _ask(service, "/mission run plan", message_id="digest")
    span = _span(response)
    assert response["details"]["execution_state"] == "BLOCKED"
    assert span["status"] == "ERROR"
    assert span["attributes"]["nexus.state"] == "BLOCKED"
    assert span["attributes"]["nexus.check_result"] == "STOP"
    assert span["attributes"]["nexus.error_class"] == "DIGEST_MISMATCH"
    assert "DIGEST_MISMATCH" in response["details"]["errors"]


def test_timeout_on_a_controlled_clock_stays_blocked(tmp_path, monkeypatch):
    assert sdk_installed() is True
    import core.task_queue as task_queue

    class _Clock:
        instant = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant

        @staticmethod
        def fromisoformat(value):
            return datetime.fromisoformat(value)

    monkeypatch.setattr(task_queue, "datetime", _Clock)
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)

    def _timeout(*_args, **_kwargs):
        _Clock.instant = _Clock.instant + timedelta(seconds=900)
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("jarvis_v1.mission_planner.consult_plan", _timeout)
    service = _service(tmp_path)
    folder = tmp_path / "sources"
    folder.mkdir()
    master = folder / "master.md"
    report = folder / "report.json"
    master.write_text("master", encoding="utf-8")
    report.write_text("{}", encoding="utf-8")
    root = tmp_path / "engineering_mission_plan"
    root.mkdir()
    (root / "mission_plan.json").write_text("{}\n", encoding="utf-8")
    from jarvis_v1.mission_planner import PlanSources

    service._mission_plan_sources = PlanSources(
        master=master, report=report,
        expected_master_sha256=hashlib.sha256(master.read_bytes()).hexdigest(),
        expected_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
    service._mission_plan_root = root
    started = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
    response = _ask(service, "/mission run plan", message_id="timeout")
    span = _span(response)
    assert _Clock.instant - started == timedelta(seconds=900)
    assert response["details"]["execution_state"] == "BLOCKED"
    assert response["status"] != "COMPLETED"
    assert span["status"] == "ERROR"
    assert span["attributes"]["nexus.state"] == "BLOCKED"
    assert span["attributes"]["nexus.error_class"] == "TimeoutError"
    assert span["attributes"]["nexus.check_result"] == "STOP"
    assert "simulated timeout" not in json.dumps(span)


def test_replay_does_not_rerun_and_the_sdk_does_not_dedupe(tmp_path, monkeypatch):
    assert sdk_installed() is True
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    first = _ask(service, "/mission run plan", message_id="first")
    known = {row["event_id"] for row in service.ledger.read_all()}
    second = _ask(service, "/mission run plan", message_id="second")
    first_span = _span(first)
    second_span = _span(second)
    added = [row["event_type"] for row in service.ledger.read_all() if row["event_id"] not in known]
    claims = [row for row in service.ledger.read_all() if row["event_type"] == "TASK_CLAIMED"]
    assert first["details"]["executed_this_request"] is True
    assert second["details"]["executed_this_request"] is False
    assert second["details"]["task_id"] == first["details"]["task_id"]
    assert len(claims) == 1
    assert added == ["USER_MESSAGE_RECEIVED", "TASK_STATUS_REQUESTED"]
    assert first_span["attributes"]["nexus.application_executed"] is True
    assert second_span["attributes"]["nexus.application_executed"] is False
    assert first_span["trace_id"] != second_span["trace_id"]
    assert second["details"]["telemetry"]["ledger_written"] is False


def test_real_span_drops_sensitive_values():
    assert sdk_installed() is True
    result = observe_mission({
        "mission_id": PLAN_MISSION_ID,
        "task_id": "TASK_SAFE",
        "capability_id": "mission_plan_consult",
        "executor": "deterministic_worker",
        "state": "COMPLETED",
        "duration_seconds": 0.2,
        "attempts": 1,
        "check_result": "PASS",
        "numeric_cost": 0,
        "application_executed": True,
        "prompt": "private prompt",
        "document": "sealed holdout contents",
        "token": "broker-token",
        "password": "secret-password",
        "files_read": [r"C:\Users\User\sealed\holdout.csv"],
    })
    blob = json.dumps(result)
    assert result["spans"][0]["status"] == "OK"
    for marker in ("private prompt", "sealed holdout", "broker-token", "secret-password", "holdout.csv", "\\"):
        assert marker not in blob
    assert result["fields"]["numeric_cost"] == "UNKNOWN"
    assert result["ledger_written"] is False
    assert result["network"] is False


def test_graph_records_the_verified_pipeline_without_permission():
    assert sdk_installed() is True
    graph = build_capability_graph(ROOT)
    provider = next(row for row in graph["providers"] if row["provider_id"] == OTEL_PROVIDER_ID)
    assert provider["declared_availability"] == "AVAILABLE_TESTED"
    assert provider["evidence"]["available"] is True
    assert provider["evidence"]["tested"] is True
    assert provider["evidence"]["observed"] is True
    assert provider["evidence"]["blocked"] is None
    assert provider["execution_authorized"] is False
    assert provider["permissions"]["tools"] == []
    assert provider["permissions"]["mt5_access"] is False
    assert provider["cost"]["numeric"] == "UNKNOWN"
    assert provider["source"]["network"] is False
    assert provider["source"]["exporter"] == "InMemorySpanExporter"
