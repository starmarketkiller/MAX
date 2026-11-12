"""Security and grounding tests for the isolated awareness skills."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from jarvis_v1.awareness.export_status import status_export
from jarvis_v1.awareness.grant import ReadGrant, SessionStore
from jarvis_v1.awareness.grounding import answer, grounding_prompt, unsupported_claims
from jarvis_v1.awareness.sandbox import PathRejected, resolve_allowed
from jarvis_v1.awareness.skills import get_mission_report, get_nexus_status, list_active_missions

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "NEXUS_JV07_LOCAL_CHAT" / "JARVIS_STATUS_EXPORT_V1.schema.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 11, 12, 11, 0, tzinfo=timezone.utc)


def grant(*skills, revoked=False):
    return ReadGrant("local-operator", "session-a", frozenset(skills), session_generation=2, revoked=revoked)


def tree(tmp_path: Path, queue=None, report=None, report_name="TASK_BLOCKED.md"):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/cursor/jv08\n", encoding="utf-8")
    (tmp_path / ".git" / "worktrees" / "phase5a-p0-safety-tests").mkdir(parents=True)
    (tmp_path / ".git" / "worktrees" / "phase5a-p0-safety-tests" / "HEAD").write_text("abc\n", encoding="utf-8")
    runtime = tmp_path / "server" / "orchestrator_v1" / "runtime_state"
    runtime.mkdir(parents=True)
    if queue is not None:
        (runtime / "task_queue_v1.json").write_text(json.dumps(queue), encoding="utf-8")
    reports = tmp_path / "NEXUS_JV07_LOCAL_CHAT"
    reports.mkdir()
    body = report if report is not None else "Prossimi tre passi:\n\n1. Primo passo reale.\n2. Secondo.\n3. Terzo.\n"
    (reports / "JV07_LOCAL_CHAT_RELIABILITY.md").write_text(body, encoding="utf-8")
    if report_name:
        (reports / report_name).write_text("Stato: COMPLETED\n", encoding="utf-8")
    cc = tmp_path / "NEXUS_CC01_INTEGRATION"
    cc.mkdir()
    (cc / "CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md").write_text("Stato: REPORTED\n", encoding="utf-8")
    (tmp_path / "LocalBridge").mkdir()
    (tmp_path / "LocalBridge" / ".env").write_text("TOKEN=secret-value\n", encoding="utf-8")
    return tmp_path


def blocked_queue():
    return {"TASK_BLOCKED": {
        "task_id": "TASK_BLOCKED",
        "state": "BLOCKED",
        "executor": "TIER4_CODEX",
        "updated_at": "2026-11-12T10:00:00+00:00",
        "manifest": {"title": "Missione ferma", "preferred_executor": "TIER4_CODEX"},
        "action_params": {"secret": "do-not-copy"},
    }}


def test_project_available_and_blocked_mission_come_from_the_queue(tmp_path):
    root = tree(tmp_path, blocked_queue())
    status = get_nexus_status(grant("get_nexus_status"), root, now=NOW,
                             health_probe=lambda _timeout: {"reachable": True, "ollama_reachable": True})
    missions = list_active_missions(grant("list_active_missions"), root, now=NOW)
    assert status["state"] == "AVAILABLE"
    assert status["facts"][0]["source"] == ".git/HEAD"
    assert missions["facts"][0]["task_id"] == "TASK_BLOCKED"
    assert missions["facts"][0]["state"] == "BLOCKED"
    assert "do-not-copy" not in json.dumps(missions)


def test_missing_report_is_declared(tmp_path):
    root = tree(tmp_path, {})
    result = get_mission_report(grant("get_mission_report"), root, "JV-06", now=NOW)
    assert result["state"] == "REPORT_ABSENT"
    assert result["facts"] == []


def test_contradictory_and_stale_sources_stay_separate(tmp_path):
    root = tree(tmp_path, blocked_queue())
    result = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED", now=NOW)
    assert result["state"] == "CONTRADICTORY"
    assert {item["state"] for item in result["facts"]} == {"BLOCKED", "COMPLETED"}
    stale = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED",
                              now=NOW + timedelta(days=30))
    assert "REPORT_STALE" in stale["limits"]


def test_ambiguous_question_does_not_call_the_model(tmp_path):
    called = []
    result = answer("fammi il rapporto", grant("get_mission_report"), tmp_path,
                    ask=lambda prompt: called.append(prompt))
    assert result["state"] == "AMBIGUOUS"
    assert called == []


def test_unauthorized_path_secret_and_timeout(tmp_path):
    root = tree(tmp_path, blocked_queue())
    with pytest.raises(PathRejected):
        resolve_allowed(root, "../LocalBridge/.env")
    with pytest.raises(PathRejected):
        resolve_allowed(root, "MQL5/Experts/NEXUS_EA_v2.mq5")
    denied = answer("rapporto ..\\.env", grant("get_mission_report"), root, ask=lambda prompt: {"reply": "no"})
    assert denied["state"] == "DENIED"
    assert "secret-value" not in json.dumps(denied)

    def slow(_path, _timeout):
        raise TimeoutError("slow")

    timed = list_active_missions(grant("list_active_missions"), root, reader=slow, now=NOW)
    assert timed["limits"] == ["SOURCE_TIMEOUT"]
    before = (root / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json").read_bytes()
    list_active_missions(grant("list_active_missions"), root, now=NOW)
    assert (root / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json").read_bytes() == before


def test_sessions_are_isolated_and_revocation_denies_the_skill(tmp_path):
    root = tree(tmp_path, blocked_queue())
    sessions = SessionStore()
    first = grant("list_active_missions")
    answer("missioni bloccate", first, root, ask=lambda prompt: {"reply": "ok"}, sessions=sessions)
    other = ReadGrant("local-operator", "session-b", frozenset({"list_active_missions"}))
    assert sessions.get(other) is None
    assert sessions.get(first)["facts"][0]["task_id"] == "TASK_BLOCKED"
    denied = answer("missioni bloccate", grant("get_nexus_status"), root, ask=lambda prompt: {"reply": "no"})
    assert denied["error"] == "SKILL_REJECTED"
    revoked = answer("a che punto e' NEXUS", grant("get_nexus_status", revoked=True), root,
                     ask=lambda prompt: {"reply": "no"})
    assert revoked["error"] == "GRANT_REVOKED"


def test_model_timeout_falls_back_without_inventing(tmp_path):
    root = tree(tmp_path, blocked_queue())
    result = answer("a che punto siamo con NEXUS", grant("get_nexus_status"), root,
                    health_probe=lambda _timeout: {"reachable": False, "ollama_reachable": False},
                    ask=lambda prompt: {"ok": False, "error": "GATEWAY_HTTP_5XX",
                                       "gateway_error": "GENERATION_TIMEOUT"}, now=NOW)
    assert result["model_grounded"] is False
    assert result["model_error"] == "GENERATION_TIMEOUT"
    assert "TASK_" not in result["reply"]


def test_model_inventions_are_rejected_and_export_has_no_capabilities(tmp_path):
    root = tree(tmp_path, blocked_queue())
    result = answer("a che punto siamo con NEXUS", grant("get_nexus_status"), root,
                    health_probe=lambda _timeout: {"reachable": True, "ollama_reachable": False},
                    ask=lambda prompt: {"reply": "TASK_INVENTED e' bloccata al 90%."}, now=NOW)
    assert result["model_grounded"] is False
    assert "TASK_INVENTED" not in result["reply"]
    assert "90%" not in result["reply"]
    export = status_export(result["packet"], grant("get_nexus_status"), generated_at=NOW)
    jsonschema.validate(export, SCHEMA)
    assert export["capabilities"] == []
    assert export["missions"] == {"read": False, "authorized": []}
    assert export["scope"] == "status-readonly"
    prompt = grounding_prompt("domanda", result["packet"])
    assert "secret-value" not in prompt
    assert unsupported_claims("siamo al 12%", result["packet"])["uncited_percentages"] == ["12%"]


def test_package_has_no_order_or_tunnel_surface():
    text = "\n".join(path.read_text(encoding="utf-8")
                     for path in (ROOT / "server" / "jarvis_v1" / "awareness").glob("*.py"))
    for banned in ("OrderSend", "cloudflare", "trade_order", "BaseHTTPRequestHandler"):
        assert banned not in text
