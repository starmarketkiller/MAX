"""PR08 first authenticated productive read-only mission. Fixture identity is not real VEGETA or OWNER admission."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _PR08(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr08_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import review_bridge, common, loop
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta
        self.bridge, self.common, self.loop, self.pa, self.sd = review_bridge, common, loop, pa, sd
        self.owner = owner_session(pa, "pr08-owner")
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_unadmitted_prepare_refuses_before_donor_io(self):
        other = tempfile.mkdtemp(prefix="nexus_pr08_unadm_")
        os.environ["NEXUS_MIN_STATE"] = other
        reads = []
        real_read = Path.read_bytes

        def spy(path, *a, **k):
            reads.append(str(path))
            return real_read(path, *a, **k)

        try:
            with patch.object(Path, "read_bytes", spy):
                with self.assertRaises(self.bridge.ReviewRefused) as ctx:
                    self.bridge.prepare_readonly_attempt(1)
                self.assertEqual(ctx.exception.reason, "OWNER_ADMISSION_REQUIRED")
            self.assertFalse(any("OAC-001.OAC-001-C1.json" in p for p in reads))
            with self.assertRaises(self.bridge.ReviewRefused) as submit_ctx:
                self.loop.submit_readonly_oac011()
            self.assertEqual(submit_ctx.exception.reason, "OWNER_ADMISSION_REQUIRED")
        finally:
            os.environ["NEXUS_MIN_STATE"] = self.tmp
            shutil.rmtree(other, ignore_errors=True)
        prepared = json.loads((self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
        self.assertEqual(prepared["admission_status"], "PREPARED_NOT_ADMITTED")

    def test_owner_admission_is_session_bound_and_claim_bound(self):
        rec = self.bridge.require_owner_admission(claim_token=self.token, attempt=self.attempt)
        self.assertEqual(rec["mission_id"], "OAC-011")
        self.assertEqual(rec["claim_token_sha256"], self.prepared["snapshot"]["claim_token_sha256"])
        self.assertEqual(rec["contract_sha256"], self.prepared["snapshot"]["contract_sha256"])
        stranger = self.pa.admit_from_session(
            "synthetic", lambda _: {"sub": "mario", "jti": "pr08-mario", "exp": __import__("time").time() + 300},
            kinds=["independent_review"])
        with self.assertRaises(self.bridge.ReviewRefused) as ctx:
            self.bridge.admit_owner_readonly(stranger)
        self.assertEqual(ctx.exception.reason, "OWNER_SESSION_REQUIRED")

    def test_consume_drives_coordinator_completion(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(consumed["accepted"])
        self.assertEqual(consumed["completion"]["outcome"], "COMPLETED_READ_ONLY")
        self.assertEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        again = self.bridge.run_readonly_coordinator(self.token)
        self.assertEqual(again["outcome"], "COMPLETED_READ_ONLY")
        replay = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(replay["accepted"])
        self.assertTrue(replay["idempotent"])

    def test_stop_after_intent_does_not_complete_queue(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_intent"
        # consume writes consume then continue; crash after intent
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(consumed["accepted"])
        self.assertEqual(consumed["completion"]["reason"], "COMPLETION_INTERRUPTED")
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        (Path(self.tmp) / "STOP").write_text("stop", encoding="utf-8")
        blocked = self.bridge.reconcile_readonly_completion(self.token, principal=principal)
        self.assertEqual(blocked["reason"], "STOP_PRESENT")
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        (Path(self.tmp) / "STOP").unlink()
        done = self.bridge.reconcile_readonly_completion(self.token, principal=principal)
        self.assertEqual(done["outcome"], "COMPLETED_READ_ONLY")

    def test_revocation_blocks_reconcile(self):
        issued, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_intent"
        self.bridge.consume_review(principal, "OAC-011", 1)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        self.sd.revoke(self.store, self.owner, issued.delegation_id)
        blocked = self.bridge.reconcile_readonly_completion(self.token, principal=principal)
        self.assertFalse(blocked.get("accepted"))
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")

    def test_f2_reader_requires_scoped_principal(self):
        with self.assertRaises(self.bridge.ReviewRefused):
            self.bridge.authorize_f2_reader(None, "OAC-011", 1)
        self.bridge.authorize_f2_reader(self.owner, "OAC-011", 1)
        _, principal = self.vegeta()
        self.bridge.authorize_f2_reader(principal, "OAC-011", 1)
        stranger = self.pa.admit_from_session(
            "synthetic", lambda _: {"sub": "mario", "jti": "pr08-f2", "exp": __import__("time").time() + 300},
            kinds=["independent_review"])
        with self.assertRaises(self.bridge.ReviewRefused):
            self.bridge.authorize_f2_reader(stranger, "OAC-011", 1)
        with self.assertRaises(self.bridge.ReviewRefused):
            self.bridge.authorize_f2_reader(principal, "OAC-011", 2)
