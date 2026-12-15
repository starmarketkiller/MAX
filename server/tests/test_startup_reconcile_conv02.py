"""Convergence 02 / Mission B: opt-in startup reconciliation on the ORIGINAL startup/resume path (never on by default)."""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core import startup_reconcile as sr  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
from test_non_blocking_policy_gate_03 import Env, manifest  # noqa: E402
from test_task_lifecycle_reconciler_fam01 import crash_after_queue, types  # noqa: E402


@pytest.fixture(autouse=True)
def _no_ambient_opt_in(monkeypatch):
    monkeypatch.delenv(sr.MODE_ENV, raising=False)


def world(tmp_path):
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    return orch, orch.queue, orch.ledger


def test_default_is_withheld_and_writes_nothing_even_with_a_gap(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    report = sr.observe(queue, ledger, "startup", min_age_seconds=0)
    assert report["reason"] == "ACTIVATION_WITHHELD" and report["activated"] is False and report["writes"] == 0
    assert types(ledger, "TASK_A") == []


@pytest.mark.parametrize("value", ["", "on", "true", "1", "APPLY ", "yes"])
def test_only_the_exact_opt_in_values_activate(value, monkeypatch):
    monkeypatch.setenv(sr.MODE_ENV, value)
    assert sr.configured_mode() == ("apply" if value.strip().lower() == "apply" else "off")


def test_observe_mode_reports_the_gap_and_writes_nothing(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    report = sr.observe(queue, ledger, "startup", mode="observe", min_age_seconds=0)
    assert report["reason"] == "OBSERVED" and report["activated"] is True and report["applied"] is False
    assert report["missing"] == 2 and report["writes"] == 0 and types(ledger, "TASK_A") == []


def test_apply_mode_repairs_once_and_a_second_start_writes_nothing(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    first = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=0)
    assert first["reason"] == "APPLIED" and first["writes"] == 2 and sorted(types(ledger, "TASK_A")) == ["TASK_CREATED", "TASK_QUEUED"]
    second = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=0)
    assert second["writes"] == 0 and sorted(types(ledger, "TASK_A")) == ["TASK_CREATED", "TASK_QUEUED"]


def test_a_task_younger_than_the_grace_period_is_left_alone(tmp_path):
    """A submit in another process may still be about to append its own events with a plain append: touching it could duplicate TASK_CREATED."""
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    report = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=3600)
    assert report["deferred"] == 1 and report["writes"] == 0 and types(ledger, "TASK_A") == []


def test_the_default_grace_period_applies_when_none_is_given(tmp_path, monkeypatch):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    monkeypatch.setattr(sr, "GRACE_SECONDS", 3600.0)
    report = sr.observe(queue, ledger, "startup", mode="apply")
    assert report["deferred"] == 1 and report["writes"] == 0


def test_a_task_with_an_unreadable_age_is_never_repaired(tmp_path):
    from orchestrator_v1.core.task_lifecycle_reconciler import reconcile_lifecycle

    class Q:
        def list_all(self):
            return [{"task_id": "TASK_X", "state": "QUEUED", "manifest": {"title": "t", "task_type": "CODE"}, "created_at": "not-a-date"}]

    orch, queue, ledger = world(tmp_path)
    report = reconcile_lifecycle(Q(), ledger, apply=True, min_age_seconds=1)
    assert report["deferred"] == ["TASK_X"] and report["appended"] == [] and ledger.read_all() == []


def test_apply_mode_also_repairs_a_missing_research_proposal_event_once(tmp_path):
    from test_decision_reconciler_01 import wipe_ledger
    from test_research_review_01 import events, make_world
    svc, task = make_world(tmp_path)
    wipe_ledger(svc)
    seen = sr.observe(svc.queue, svc.ledger, "startup", mode="observe", min_age_seconds=0)
    assert seen["writes"] == 0 and events(svc, task, "APPROVAL_REQUIRED") == []
    first = sr.observe(svc.queue, svc.ledger, "startup", mode="apply", min_age_seconds=0)
    again = sr.observe(svc.queue, svc.ledger, "startup", mode="apply", min_age_seconds=0)
    assert first["writes"] >= 1 and again["writes"] == 0 and len(events(svc, task, "APPROVAL_REQUIRED")) == 1


def test_a_timestamp_without_a_timezone_is_read_as_utc_and_still_eligible_when_old(tmp_path):
    from orchestrator_v1.core.task_lifecycle_reconciler import reconcile_lifecycle

    class Q:
        def list_all(self):
            return [{"task_id": "TASK_N", "state": "QUEUED", "manifest": {"title": "t", "task_type": "CODE"}, "created_at": "2020-01-01T00:00:00"}]

    orch, queue, ledger = world(tmp_path)
    report = reconcile_lifecycle(Q(), ledger, apply=False, min_age_seconds=60)
    assert report["deferred"] == [] and report["checked"] == 1


def test_advanced_task_is_reported_unrecoverable_never_invented(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    queue.transition("TASK_A", "RUNNING")
    report = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=0)
    assert report["unrecoverable"] == 1 and types(ledger, "TASK_A") == ["TASK_CREATED"]


def test_a_reconciler_error_never_stops_startup(tmp_path, monkeypatch):
    orch, queue, ledger = world(tmp_path)
    import orchestrator_v1.core.task_lifecycle_reconciler as lr

    def boom(*a, **k):
        raise RuntimeError("induced")
    monkeypatch.setattr(lr, "reconcile_lifecycle", boom)
    report = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=0)
    assert report["reason"] == "RECONCILE_ERROR" and report["error"] == "RuntimeError" and report["writes"] == 0


def test_an_unqualified_ledger_never_activates_even_when_opted_in(tmp_path, monkeypatch):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    monkeypatch.setattr(type(ledger), "cross_process_writer", False, raising=False)
    report = sr.observe(queue, ledger, "startup", mode="apply", min_age_seconds=0)
    assert report["reason"] == "LEDGER_WRITER_SERIALIZATION_UNQUALIFIED" and types(ledger, "TASK_A") == []


def test_the_real_dispatcher_start_repairs_after_a_stop_when_opted_in(tmp_path, monkeypatch):
    env = Env(tmp_path)
    crash_after_queue(env.orch, "TASK_A")
    monkeypatch.setenv(sr.MODE_ENV, "apply")
    monkeypatch.setattr(sr, "GRACE_SECONDS", 0.0)
    assert env.dispatcher.start() is True
    try:
        assert env.dispatcher.reconciliation["reason"] == "APPLIED" and env.dispatcher.reconciliation["writes"] == 2
    finally:
        env.dispatcher.stop()
    assert types(env.ledger, "TASK_A").count("TASK_CREATED") == 1


def test_the_real_dispatcher_start_is_unchanged_without_opt_in(tmp_path):
    env = Env(tmp_path)
    crash_after_queue(env.orch, "TASK_A")
    assert env.dispatcher.start() is True
    try:
        assert env.dispatcher.reconciliation["reason"] == "ACTIVATION_WITHHELD"
    finally:
        env.dispatcher.stop()
    assert "TASK_CREATED" not in types(env.ledger, "TASK_A")


def test_two_starting_processes_leave_exactly_one_event_each(tmp_path):
    orch, queue, ledger = world(tmp_path)
    for i in range(6):
        crash_after_queue(orch, "TASK_S%d" % i, key="k%d" % i)
    code = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        from orchestrator_v1.core.orchestrator import Orchestrator
        from orchestrator_v1.core import startup_reconcile as sr
        o = Orchestrator(queue_path=%r, ledger_path=%r)
        sr.observe(o.queue, o.ledger, "startup", mode="apply", min_age_seconds=0)
    """) % (str(SERVER), str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(3)]
    assert [p.wait(timeout=120) for p in procs] == [0, 0, 0]
    for i in range(6):
        assert sorted(types(ledger, "TASK_S%d" % i)) == ["TASK_CREATED", "TASK_QUEUED"]
