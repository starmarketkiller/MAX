"""PR06 review-bridge negatives retained on PR07 with live TaskQueue claims.
Isolated fixtures are not real VEGETA authentication and do not admit OAC-011."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _Bridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr06_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import review_bridge, common, loop
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta
        self.bridge, self.common, self.loop, self.pa, self.sd = review_bridge, common, loop, pa, sd
        self.owner = owner_session(pa, "pr06-owner")
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_nominal_submit_consume_and_f2_same_attempt(self):
        issued, principal = self.vegeta()
        submitted = self.bridge.submit_review(principal, self.packet)
        self.assertTrue(submitted["accepted"])
        self.assertFalse(submitted["execution_authorized"])
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(consumed["accepted"])
        again = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(again["accepted"])
        self.assertTrue(again["idempotent"])
        f2 = self.bridge.f2_readback("OAC-011", 1)
        self.assertTrue(f2["accepted"])
        self.assertTrue(f2["review_consumed"])
        self.assertFalse(f2["execution_authorized"])
        self.assertEqual(f2["gate"], "CLOSED")
        self.assertEqual(f2["attempt"], 1)
        self.assertEqual(f2["receipt"]["attempt"], 1)
        self.assertEqual(self.loop.native_review_status()["gate"], "CLOSED")
        prepared = json.loads((self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
        self.assertEqual(prepared["admission_status"], "PREPARED_NOT_ADMITTED")

    def test_textual_accept_and_forged_principal_are_refused(self):
        _, principal = self.vegeta()
        textual = self.bridge.submit_review(principal, dict(self.packet, verdict="ACCEPT"))
        self.assertEqual(textual["reason"], "TEXTUAL_ACCEPT_REFUSED")
        forged = self.bridge.submit_review({"subject": "service:vegeta"}, self.packet)
        self.assertEqual(forged["reason"], "REVIEWER_NOT_ADMITTED")

    def test_improper_delegation_owner_and_claim_are_refused(self):
        other = self.sd.issue(self.store, self.owner, service_id="other-svc", kinds=["independent_review"], ttl_s=120)
        stranger = self.sd.admit_from_delegation(self.store, other.secret, kinds=["independent_review"])
        self.assertEqual(self.bridge.submit_review(stranger, self.packet)["reason"], "REVIEWER_ROLE_NOT_AUTHORIZED")
        self.assertEqual(self.bridge.submit_review(self.owner, self.packet)["reason"], "REVIEWER_NOT_INDEPENDENT")
        session = self.pa.admit_from_session(
            "synthetic", lambda _: {"sub": "mario", "jti": "pr06-mario", "exp": time.time() + 300},
            kinds=["independent_review"])
        self.assertEqual(self.bridge.submit_review(session, self.packet)["reason"], "REVIEWER_ROLE_NOT_AUTHORIZED")

    def test_expiry_revocation_and_stop_are_refused_at_consume(self):
        issued, principal = self.vegeta(ttl=1)
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        time.sleep(1.2)
        expired = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertFalse(expired["accepted"])
        issued2, principal2 = self.vegeta()
        self.sd.revoke(self.store, self.owner, issued2.delegation_id)
        self.assertFalse(self.bridge.consume_review(principal2, "OAC-011", 1)["accepted"])
        issued3, principal3 = self.vegeta()
        (Path(self.tmp) / "STOP").write_text("stop", encoding="utf-8")
        self.assertEqual(self.bridge.submit_review(principal3, self.packet)["reason"], "STOP_PRESENT")
        self.assertEqual(self.bridge.f2_readback("OAC-011", 1)["reason"], "STOP_PRESENT")

    def test_forgery_mismatch_and_replay_conflict(self):
        _, principal = self.vegeta()
        bad = dict(self.packet, artifact_sha256="f" * 64)
        self.assertTrue(self.bridge.submit_review(principal, bad)["reason"].startswith("REVIEW_PROVENANCE_MISMATCH"))
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        replay = self.bridge.submit_review(principal, dict(self.packet, verdict="APPROVE"))
        self.assertTrue(replay["accepted"])
        self.assertTrue(replay["idempotent"])
        artifact = Path(self.tmp) / "verified" / "OAC-011" / "1" / "artifact.json"
        artifact.write_text(json.dumps({"tampered": True}), encoding="utf-8")
        self.assertEqual(self.bridge.f2_readback("OAC-011", 1)["reason"], "PERSISTED_EVIDENCE_MISMATCH")

    def test_concurrent_submit_is_single_decision(self):
        _, principal = self.vegeta()
        results = []

        def run():
            results.append(self.bridge.submit_review(principal, self.packet))

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r.get("accepted")), 2)
        lines = (Path(self.tmp) / "independent_reviews.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)

    def test_recovery_readback_after_reopen(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        from importlib import reload
        from jarvis_v1.minimum import review_bridge
        reload(review_bridge)
        f2 = review_bridge.f2_readback("OAC-011", 1)
        self.assertTrue(f2["accepted"])
        self.assertTrue(f2["historical_only"])
        self.assertFalse(f2["review_consumed"])
        self.assertFalse(f2["execution_authorized"])
        self.assertEqual(f2["gate"], "CLOSED")
        self.assertEqual(f2["decision"]["attempt"], 1)
        self.assertEqual(f2["receipt"]["mission_id"], "OAC-011")
