"""The 900 second dispatcher lease, observed with a controlled clock.

The test does not wait 900 seconds and does not claim a broker or a model.
Rollback: delete this file.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

# MASTER-UNIFICATION-01: il test importava `core.*` contando su un sys.path preparato da altri moduli di test
# (fallisce da solo con ModuleNotFoundError). Percorso reso esplicito: stesso import, stessa verifica.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "orchestrator_v1")))

import core.task_queue as task_queue
from core.task_queue import new_task_id
from test_b02_jarvis_indirect_execution_boundary import _service

LEASE_SECONDS = 900


class _Clock:
    instant = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.instant

    @staticmethod
    def fromisoformat(value):
        return datetime.fromisoformat(value)


def _manifest():
    return {
        "task_id": new_task_id(), "title": "lease", "objective": "osservare il lease",
        "task_type": "DOCUMENTATION", "work_type": "routine_summary", "priority": "NORMAL",
        "risk_level": "A1", "scientific_risk": "LOW", "code_risk": "NONE",
        "financial_risk": "NONE", "required_capabilities": ["summaries"],
        "deterministic_tools_available": True, "repo_scope": "none", "files_allowed": [],
        "files_forbidden": [], "dependencies": [], "blockers": [],
        "expected_artifacts": ["RESULT_PACKET_V1"], "success_criteria": ["lease osservato"],
        "verifier": "none", "estimated_complexity": "SMALL", "estimated_runtime": "durable",
        "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": ["TIER2_LOCAL_STRONG"], "approval_required": "REVIEW_REQUIRED",
        "created_by": "lease-clock", "created_at": "2026-11-18T08:00:00+00:00",
        "tenant_id": "tenant-1", "account_scope_id": None,
    }


def test_claim_expires_at_900_seconds_without_completing(tmp_path, monkeypatch):
    monkeypatch.setattr(task_queue, "datetime", _Clock)
    service = _service(tmp_path)
    task_id, _created = service.orchestrator.submit_idempotent(
        _manifest(), idempotency_scope="lease", idempotency_key="lease",
        action="consult_mission_plan", action_params={})
    first = service.queue.claim_next("owner-a", lease_seconds=LEASE_SECONDS)
    assert first["task_id"] == task_id
    token = first["dispatch_claim"]["token"]
    held = datetime.fromisoformat(first["dispatch_claim"]["lease_expires_at"])
    assert held - _Clock.instant == timedelta(seconds=LEASE_SECONDS)

    _Clock.instant = _Clock.instant + timedelta(seconds=LEASE_SECONDS - 1)
    assert service.queue.claim_next("owner-b", lease_seconds=LEASE_SECONDS) is None
    still = service.queue.get(task_id)
    assert still["state"] == "QUEUED"
    assert still["dispatch_claim"]["token"] == token

    _Clock.instant = _Clock.instant + timedelta(seconds=2)
    second = service.queue.claim_next("owner-b", lease_seconds=LEASE_SECONDS)
    assert second["task_id"] == task_id
    assert second["dispatch_claim"]["token"] != token
    assert second["state"] == "QUEUED"
    assert service.queue.get(task_id)["state"] != "COMPLETED"
