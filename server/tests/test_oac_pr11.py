"""PR11 terminal recovery, STOP acknowledgement and historical readback.
Fixture identity is not real VEGETA or OWNER admission."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _PR11(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr11_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        os.environ["NEXUS_SERVICE_DELEGATIONS"] = str(Path(self.tmp) / "delegations.json")
        from jarvis_v1.minimum import review_bridge, common, loop
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta
        self.bridge, self.common, self.loop = review_bridge, common, loop
        self.pa, self.sd = pa, sd
        self.owner = owner_session(pa, "pr11-owner")
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        os.environ.pop("NEXUS_SERVICE_DELEGATIONS", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_terminal_interruption_recovers_historical_receipt_once(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_transition"
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertEqual(consumed["completion"]["reason"], "COMPLETION_INTERRUPTED")
        self.assertEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        self.assertFalse((Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.json").exists())
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        recovered = self.bridge.reconcile_readonly_completion(self.token)
        self.assertEqual(recovered["outcome"], "COMPLETED_READ_ONLY")
        self.assertFalse(recovered["execution_authorized"])
        self.assertTrue(recovered["historical_receipt"])
        again = self.bridge.reconcile_readonly_completion(self.token)
        self.assertTrue(again["idempotent"])
        result = self.loop.queue().get(self.task_id)["minimum_result"]
        self.assertEqual(result["attempt"], 1)
        self.assertTrue(result.get("decision_id"))
        self.assertTrue(result.get("grant_id"))

    def test_revocation_after_commit_does_not_erase_historical_receipt(self):
        issued, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_transition"
        self.bridge.consume_review(principal, "OAC-011", 1)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        self.sd.revoke(self.store, self.owner, issued.delegation_id)
        recovered = self.bridge.reconcile_readonly_completion(self.token)
        self.assertEqual(recovered["outcome"], "COMPLETED_READ_ONLY")
        self.assertFalse(recovered["execution_authorized"])
        self.assertFalse(recovered["current_authority"])
        presented = self.bridge.present_readonly_result(1)
        self.assertTrue(presented["receipt_authentic"])
        self.assertFalse(presented["execution_authorized"])

    def test_missing_commit_evidence_is_not_reconstructed(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_transition"
        self.bridge.consume_review(principal, "OAC-011", 1)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        (Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.intent.json").write_text("{}", encoding="utf-8")
        blocked = self.bridge.reconcile_readonly_completion(self.token)
        self.assertNotEqual(blocked.get("outcome"), "COMPLETED_READ_ONLY")
        self.assertFalse((Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.json").exists())

    def test_stop_request_and_ack_are_distinct(self):
        code, denied = self.bridge.mobile_stop_control(True, lambda: False)
        self.assertEqual(code, 401)
        self.assertFalse(denied["acknowledged"])
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        code, ack = self.bridge.mobile_stop_control(True, lambda: True)
        self.assertEqual(code, 200)
        self.assertTrue(ack["acknowledged"])
        self.assertTrue(self.common.stop_requested())
        blocked = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertFalse(blocked.get("accepted"))
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")

    def test_expiry_before_commit_prevents_effect(self):
        issued, principal = self.vegeta(ttl=1)
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        time.sleep(1.2)
        blocked = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertFalse((blocked.get("completion") or {}).get("outcome") == "COMPLETED_READ_ONLY")
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")

    def test_openjarvis_bridge_is_readonly_and_release07_inactive(self):
        from jarvis_v1.minimum import openjarvis_bridge
        view = openjarvis_bridge.readonly_chain_view(1)
        self.assertFalse(view["execution_authorized"])
        self.assertFalse(view["openjarvis_release07_activated"])
        self.assertFalse(view["dispatch_authorized"])
        self.assertFalse(view["task_created"])
        self.assertEqual(view["admission_status"], "PREPARED_NOT_ADMITTED")
