"""Gate 03 / H: one bounded mission through the original pilot runtime, with the resource and protective gates composed in front of it."""
import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest
from unittest.mock import Mock, patch

import test_openjarvis_pilot_react_binding_02 as r
from jarvis_v1.openjarvis_pilot.evidence_packet import fixture_packet, now_iso
from jarvis_v1.runtime_link import MODES, run_bounded

GOOD = lambda: {"available_mib": 9000.0, "commit_percent": 40.0}  # noqa: E731


class Tests(unittest.TestCase):
    def setUp(self):
        self.w = r.Tests()
        self.w.setUp()
        self.addCleanup(self.w.doCleanups)
        self.b = self.w.b

    def packet(self, result):
        return fixture_packet(task_id=self.b.base.tid, root=self.b.root, delegation_id=self.b.g.delegation_id, payload=b"approved", result=result, start=now_iso())

    def mission(self, actions=None):
        return lambda: self.w.run_agent(actions or [r.action(), "Final Answer: done"])

    def test_a_synthetic_mission_is_labelled_synthetic_and_never_real(self):
        out = run_bounded(self.mission(), self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        self.assertEqual((out["status"], out["mode"]), ("EFFECT_OBSERVED", "SYNTHETIC_ENGINE"))
        self.assertFalse(out["model_called"])
        self.assertFalse(out["real_result"])
        self.assertFalse(out["independent_review"])
        self.assertEqual(out["packet"]["confidence"], "UNKNOWN")

    def test_a_deterministic_mission_calls_no_model(self):
        out = run_bounded(self.mission(), self.packet, mode="DETERMINISTIC", state=self.b.state)
        self.assertEqual((out["status"], out["model_called"]), ("EFFECT_OBSERVED", False))

    def test_a_false_claim_is_reconciled_not_reported_as_done(self):
        out = run_bounded(self.mission([r.action("wrong"), "Final Answer: done"]), self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        self.assertEqual(out["status"], "RECONCILIATION_REQUIRED")
        self.assertEqual(out["packet"]["artifacts_created"], [])

    def test_the_protective_state_stops_before_anything_runs(self):
        self.b.state.change(self.b.base.owner, "STOP", 2)
        run = Mock()
        out = run_bounded(run, self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        self.assertEqual((out["status"], out["reason"]), ("BLOCKED", "PROTECTIVE_STATE"))
        run.assert_not_called()

    def test_local_inference_is_deferred_without_the_heavy_lease(self):
        run = Mock()
        with patch("jarvis_v1.cache_pilot.reserved_batch.model_load_allowed", return_value=(False, "NO_LEASE")):
            out = run_bounded(run, self.packet, mode="LOCAL_INFERENCE", state=self.b.state, measure=GOOD)
        self.assertEqual((out["status"], out["reason"]), ("DEFERRED", "RESOURCE_NOT_ADMITTED"))
        run.assert_not_called()

    def test_local_inference_is_deferred_when_memory_is_short_even_with_the_lease(self):
        run = Mock()
        with patch("jarvis_v1.cache_pilot.reserved_batch.model_load_allowed", return_value=(True, "LEASE_HOLDER")):
            for bad in (lambda: {"available_mib": 900.0, "commit_percent": 40.0}, lambda: {"available_mib": 9000.0, "commit_percent": 95.0}, lambda: None, None):
                out = run_bounded(run, self.packet, mode="LOCAL_INFERENCE", state=self.b.state, measure=bad)
                self.assertEqual(out["status"], "DEFERRED")
        run.assert_not_called()

    def test_local_inference_runs_only_with_lease_and_resources_and_says_a_model_was_called(self):
        with patch("jarvis_v1.cache_pilot.reserved_batch.model_load_allowed", return_value=(True, "LEASE_HOLDER")):
            out = run_bounded(self.mission(), self.packet, mode="LOCAL_INFERENCE", state=self.b.state, measure=GOOD)
        self.assertEqual((out["status"], out["model_called"], out["real_result"]), ("EFFECT_OBSERVED", True, False))

    def test_an_error_is_reported_once_and_never_retried(self):
        run = Mock(side_effect=RuntimeError("boom"))
        out = run_bounded(run, self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        self.assertEqual((out["status"], out["reason"]), ("FAILED", "MISSION_ERROR"))
        self.assertEqual(run.call_count, 1)

    def test_there_is_no_real_provider_mode(self):
        self.assertNotIn("REAL_PROVIDER", MODES)
        for bad in ("REAL_PROVIDER", "", None, "local_inference"):
            with self.assertRaises(ValueError):
                run_bounded(Mock(), self.packet, mode=bad, state=self.b.state)

    def test_a_replayed_mission_does_not_repeat_the_effect(self):
        first = run_bounded(self.mission(), self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        second = run_bounded(self.mission(), self.packet, mode="SYNTHETIC_ENGINE", state=self.b.state)
        self.assertEqual(first["status"], "EFFECT_OBSERVED")
        self.assertEqual(second["status"], "RECONCILIATION_REQUIRED")
