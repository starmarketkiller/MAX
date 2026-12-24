"""PR05 acceptance: mandatory persisted dependency artifact, attempt equality, authenticated review refusals.
Isolated fixture wiring is not real VEGETA authentication. No invented production credentials."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr05_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import loop, receipts, common
        self.loop, self.receipts, self.common = loop, receipts, common

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fixture(self, persist=True):
        child = {"microtask_id": "IQ-C1", "module": "f1", "function": "f", "acceptance_tests": "fixture contract",
                 "depends_on": [], "contract_sha256": "a" * 64}
        mission = {"mission_id": "IQ-FIXTURE", "microtasks": [child, {"microtask_id": "IQ-C2", "depends_on": ["IQ-C1"]}]}
        vec = {"function": "f", "cases": [{"args": [1], "expect": 2}]}
        code = "def f(x): return x+1"
        h = self.common.sha256_text(code)
        rec = self.receipts.issue(
            mission_id=mission["mission_id"], microtask_id="IQ-C1", spec_sha256=self.loop._spec_sha(child),
            tests_sha256=self.common.sha256_text(child["acceptance_tests"]), oracle_sha256=self.receipts.digest(vec),
            attempt=1, author="fixture-author", impl_msg_id="fixture-impl", code_sha256=h,
            test_result_sha256="b" * 64, oracle_result_sha256="c" * 64, reviewer="fixture-reviewer",
            review_msg_id="fixture-review", review_verdict="APPROVE", claim_token_sha256="d" * 64)
        cp = self.loop.Checkpoint("TASK_IQ_FIXTURE")
        row = {"outcome": "VERIFIED_TRAINING", "receipt_mac": rec["mac"], "code_sha256": h, "attempt": 1,
               "claim_token_sha256": rec["claim_token_sha256"], "contract_sha256": child["contract_sha256"]}
        cp.data["state"] = {"active_child": "IQ-C1", "code": code, "attempt": 1, "child_buckets": {},
                            "dependency_receipts": {"IQ-C1": row}}
        cp.mark(self.loop._child_step(mission, child, "11b_receipt"), rec)
        if persist:
            vdir = Path(self.tmp) / "verified" / mission["mission_id"]
            vdir.mkdir(parents=True)
            (vdir / "f1.py").write_text(code, encoding="utf-8")
            self.common.atomic_write_json(vdir / "receipt_IQ-C1.json", rec)
        return mission, cp, row, vec


class TestT14MandatoryArtifact(_State):
    def test_missing_persisted_artifact_is_refused(self):
        mission, cp, row, vec = self.fixture(persist=False)
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertFalse(self.loop._dependency_verified(cp, mission, "IQ-C1", row))

    def test_wrong_recorded_attempt_is_refused(self):
        mission, cp, row, vec = self.fixture(persist=True)
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertTrue(self.loop._dependency_verified(cp, mission, "IQ-C1", row))
            self.assertFalse(self.loop._dependency_verified(cp, mission, "IQ-C1", dict(row, attempt=999)))

    def test_missing_child_receipt_is_refused(self):
        mission, cp, row, vec = self.fixture(persist=True)
        (Path(self.tmp) / "verified" / "IQ-FIXTURE" / "receipt_IQ-C1.json").unlink()
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertFalse(self.loop._dependency_verified(cp, mission, "IQ-C1", row))

    def test_persisted_nominal_still_accepted(self):
        mission, cp, row, vec = self.fixture(persist=True)
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertTrue(self.loop._dependency_verified(cp, mission, "IQ-C1", row))


class TestAuthenticatedReviewGate(_State):
    def _packet(self):
        rec = {"oid": "a" * 40, "mission_id": "OAC-011", "task_id": "TASK_OAC_011", "artifact_sha256": "b" * 64,
               "contract_sha256": "c" * 64, "attempt": 1, "claim_token_sha256": "d" * 64, "report_sha256": "e" * 64,
               "scope": "independent_review", "implementer": "agent-a", "verdict": "ACCEPT"}
        return rec, dict(rec)

    def test_no_principal_and_textual_accept_are_refused(self):
        rec, current = self._packet()
        refused = self.loop.accept_native_review(None, rec, current)
        self.assertFalse(refused["accepted"])
        self.assertEqual(refused["reason"], "REVIEWER_NOT_ADMITTED")
        self.assertEqual(self.loop.native_review_status()["gate"], "CLOSED")

    def test_owner_session_is_not_an_independent_reviewer(self):
        from jarvis_v1 import principal_admission as pa
        owner = pa.admit_from_session(
            "synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": "pr05-owner", "exp": time.time() + 300},
            kinds=["independent_review"])
        rec, current = self._packet()
        refused = self.loop.accept_native_review(owner, rec, current)
        self.assertFalse(refused["accepted"])
        self.assertEqual(refused["reason"], "REVIEWER_NOT_INDEPENDENT")

    def test_fixture_vegeta_delegation_wiring_is_not_real_authentication(self):
        """Isolated DelegationStore wiring only. This is not a real VEGETA identity or production grant."""
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        owner = pa.admit_from_session(
            "synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": "pr05-issue", "exp": time.time() + 300},
            kinds=["independent_review"])
        store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        issued = sd.issue(store, owner, service_id="vegeta", kinds=["independent_review"], ttl_s=120)
        principal = sd.admit_from_delegation(store, issued.secret, kinds=["independent_review"])
        rec, current = self._packet()
        accepted = self.loop.accept_native_review(principal, rec, current)
        self.assertTrue(accepted["accepted"])
        self.assertEqual(accepted["f2"]["attempt"], 1)
        self.assertTrue(self.loop.independent_decision_ok(accepted["f2"], current))
        mismatch = dict(current, artifact_sha256="f" * 64)
        self.assertFalse(self.loop.accept_native_review(principal, rec, mismatch)["accepted"])
        other = sd.issue(store, owner, service_id="other-svc", kinds=["independent_review"], ttl_s=120)
        stranger = sd.admit_from_delegation(store, other.secret, kinds=["independent_review"])
        self.assertEqual(self.loop.accept_native_review(stranger, rec, current)["reason"], "REVIEWER_ROLE_NOT_AUTHORIZED")
        sd.revoke(store, owner, issued.delegation_id)
        revoked = self.loop.accept_native_review(principal, rec, current)
        self.assertFalse(revoked["accepted"])
        self.assertEqual(self.loop.native_review_status()["gate"], "CLOSED")

    def test_oac011_pins_code_and_source_bytes(self):
        rec = json.loads((self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["admission_status"], "PREPARED_NOT_ADMITTED")
        self.assertEqual(rec["source"]["code_sha256"], "54a52eb9d6b1000e960564a73728126a5cd3187f5311a1fe9b7a211d2a3a9967")
        self.assertEqual(rec["source"]["source_file_sha256"], "bdc42342eb59ed720cab4483c26b5e34550848dd12725e38dbbdff9d8e49f4ef")
        self.assertFalse(rec["execution_authorized"])
