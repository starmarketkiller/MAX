"""Contracts that only hold if BOTH hardening lines of awareness/skills.py are present: the time budget (deadline) and the attestation registry."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone

import pytest

from jarvis_v1.awareness.skills import _budget, _head, get_mission_report, get_nexus_status, list_active_missions
from test_jv08_awareness import NOW, _attest, blocked_queue, grant, tree


def test_budget_line_an_expired_deadline_is_not_swallowed_as_a_slow_source(tmp_path):
    root = tree(tmp_path, blocked_queue())
    with pytest.raises(TimeoutError, match="DEADLINE"):
        get_nexus_status(grant("get_nexus_status"), root, now=NOW, health_probe=None, deadline=time.monotonic() - 1)


def test_budget_line_remaining_time_caps_every_source_timeout(tmp_path):
    seen = []
    root = tree(tmp_path, blocked_queue())
    get_nexus_status(grant("get_nexus_status"), root, now=NOW, timeout_s=10, deadline=time.monotonic() + 0.5,
                     health_probe=lambda t: seen.append(t) or {"reachable": True, "ollama_reachable": True})
    assert seen and seen[0] <= 0.5
    assert _budget(None, 3.0) == 3.0


def test_attestation_line_unregistered_files_never_attest_even_with_a_deadline(tmp_path):
    root = tree(tmp_path, blocked_queue())
    forged = root / "NEXUS_CC01_INTEGRATION" / "CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md"
    forged.write_text("mission_id: CC\nrevision: 9\nprovenance: attested\nattested_state: COMPLETED\n", encoding="utf-8")
    status = get_nexus_status(grant("get_nexus_status"), root, now=NOW, health_probe=None, deadline=time.monotonic() + 5)
    report = next(item for item in status["facts"] if item["subject"] == "control_center_report")
    assert report["selected"] == []
    assert status["state"] == "LAST_KNOWN"
    assert "COMPLETED" not in json.dumps([f for f in status["facts"] if f.get("provenance") == "attested"])


def test_attestation_line_a_hash_that_does_not_match_the_registry_is_not_attested(tmp_path):
    root = tree(tmp_path, blocked_queue())
    _attest(root, [{"mission_id": "JV-07", "revision": 1, "content_sha256": "0" * 64, "attested_state": "REPORTED",
                    "source": "NEXUS_JV07_LOCAL_CHAT/JV07_LOCAL_CHAT_RELIABILITY.md"}])
    result = get_mission_report(grant("get_mission_report"), root, "JV-07", now=NOW)
    fact = next(i for i in result["facts"] if i["source"].endswith("JV07_LOCAL_CHAT_RELIABILITY.md"))
    assert fact["provenance"] != "attested"
    assert result["state"] != "AVAILABLE"


def test_both_lines_repository_fact_has_the_time_of_read_the_hash_and_no_invented_commit(tmp_path):
    root = tree(tmp_path, blocked_queue())
    fact = _head(root, 2)
    assert fact["source"] == ".git/HEAD" and fact["read_at"] and fact["content_sha256"]
    assert fact["content_sha256"] == hashlib.sha256((root / ".git" / "HEAD").read_bytes()).hexdigest()
    assert "commit" not in fact  # a bare synthetic .git directory has no resolvable commit: none is invented


def test_both_lines_queue_staleness_is_still_reported_and_the_queue_hash_is_recorded(tmp_path):
    root = tree(tmp_path, blocked_queue())
    late = datetime(2027, 1, 1, tzinfo=timezone.utc)
    packet = list_active_missions(grant("list_active_missions"), root, now=late)
    assert packet["state"] == "STALE" and "QUEUE_STALE" in packet["limits"]
    assert len(packet["content_sha256"]) == 64


def test_both_lines_a_slow_source_is_a_source_timeout_not_a_deadline(tmp_path):
    root = tree(tmp_path, blocked_queue())
    def slow(path, _timeout):
        if path.name == "JV07_LOCAL_CHAT_RELIABILITY.md":
            raise TimeoutError("slow")
        return path.read_text(encoding="utf-8")

    status = get_nexus_status(grant("get_nexus_status"), root, now=NOW, health_probe=None, reader=slow,
                              deadline=time.monotonic() + 5)
    assert "SOURCE_TIMEOUT" in status["limits"]  # reported in limits (as in both source lines); not raised as a deadline


# --- MASTER-UNIFICATION-01: scadenza complessiva unica e stale_after effettivo --------------------
def test_single_overall_deadline_caps_every_read_and_marks_expiry(tmp_path):
    from jarvis_v1.awareness.skills import default_reader
    root = tree(tmp_path, blocked_queue())
    seen = []

    def slow_reader(path, timeout_s):
        seen.append(timeout_s)
        time.sleep(0.05)
        return default_reader(path, timeout_s)

    total = time.monotonic() + 1.0
    result = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED", now=NOW, reader=slow_reader,
                                timeout_s=60, deadline=total)
    assert len(seen) >= 2
    assert max(seen) <= 1.0                         # il timeout per lettura non supera il tempo residuo
    assert seen == sorted(seen, reverse=True)       # e il residuo decresce: un solo tetto, non N tetti
    assert "DEADLINE" not in result["limits"]


def test_expired_deadline_never_yields_a_partial_result_as_complete(tmp_path):
    root = tree(tmp_path, blocked_queue())
    result = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED", now=NOW,
                                deadline=time.monotonic() - 1)
    assert result["state"] == "UNAVAILABLE" and "DEADLINE" in result["limits"] and result["ok"] is False
    listing = list_active_missions(grant("list_active_missions"), root, now=NOW, deadline=time.monotonic() - 1)
    assert listing["state"] == "UNAVAILABLE"


def test_stale_after_is_applied_to_the_queue_entry_of_a_mission_report(tmp_path):
    import os
    from datetime import timedelta
    root = tree(tmp_path, blocked_queue())
    queue = root / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json"
    old = (NOW - timedelta(days=10)).timestamp()
    os.utime(queue, (old, old))
    stale = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED", now=NOW, stale_after=timedelta(days=1))
    assert "QUEUE_STALE" in stale["limits"] and stale["facts"][0]["stale"] is True
    fresh = get_mission_report(grant("get_mission_report"), root, "TASK_BLOCKED", now=NOW, stale_after=timedelta(days=30))
    assert "QUEUE_STALE" not in fresh["limits"] and not fresh["facts"][0].get("stale")
