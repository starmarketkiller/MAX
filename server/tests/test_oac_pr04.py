"""PR04 acceptance: active-child dependency, current receipt binding, issuer admission, fencing residuals.
Isolated state. No premium, no market data, no native VEGETA simulation."""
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


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr04_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import loop, mission_factory, oracle, receipts, common
        self.loop, self.F, self.receipts, self.common = loop, mission_factory, receipts, common
        self.orig_cat = loop.CATALOG_DIR
        self.cat = Path(self.tmp) / "missions"
        shutil.copytree(self.orig_cat, self.cat)
        loop.CATALOG_DIR = self.cat
        self.oracle, self.orig_orc = oracle, oracle.ORACLE_DIR
        oracle.ORACLE_DIR = self.cat / "oracles"

    def tearDown(self):
        self.loop.CATALOG_DIR = self.orig_cat
        self.oracle.ORACLE_DIR = self.orig_orc
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _nominal(self, persist=False):
        child = {"microtask_id": "IQ-C1", "module": "f1", "function": "f", "acceptance_tests": "fixture contract",
                 "depends_on": [], "contract_sha256": "a" * 64}
        nxt = {"microtask_id": "IQ-C2", "module": "f2", "function": "g", "depends_on": ["IQ-C1"]}
        mission = {"mission_id": "IQ-FIXTURE", "microtasks": [child, nxt]}
        vec = {"function": "f", "cases": [{"args": [1], "expect": 2}]}
        code = "def f(x): return x+1"
        h = self.common.sha256_text(code)
        rec = self.receipts.issue(
            mission_id=mission["mission_id"], microtask_id=child["microtask_id"], spec_sha256=self.loop._spec_sha(child),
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
        return mission, cp, row, vec, code


class TestT14ActiveChild(_State):
    def test_nominal_prior_child_active_then_bucketed(self):
        mission, cp, row, vec, _ = self._nominal(persist=True)
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertTrue(self.loop._dependency_verified(cp, mission, "IQ-C1", row))
            self.loop._activate_child_state(cp, "IQ-C2")
            self.assertTrue(self.loop._dependency_verified(cp, mission, "IQ-C1", row))

    def test_persisted_artifact_mismatch_is_refused(self):
        mission, cp, row, vec, _ = self._nominal(persist=True)
        (Path(self.tmp) / "verified" / "IQ-FIXTURE" / "f1.py").write_text("def f(x): return 0\n", encoding="utf-8")
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertFalse(self.loop._dependency_verified(cp, mission, "IQ-C1", row))

    def test_two_child_chain_requires_current_contract(self):
        mission, cp, row, vec, code = self._nominal(persist=True)
        bad = dict(row, contract_sha256="0" * 64)
        with patch.object(self.loop, "_oracle_for", return_value=vec):
            self.assertTrue(self.loop._dependency_verified(cp, mission, "IQ-C1", row))
            self.assertFalse(self.loop._dependency_verified(cp, mission, "IQ-C1", bad))
            self.loop._activate_child_state(cp, "IQ-C2")
            self.assertEqual(cp.data["state"]["child_buckets"]["IQ-C1"]["code"], code)


class TestAuthorityAndEvidence(_State):
    def test_oracle_without_live_session_is_refused(self):
        with self.assertRaises(self.F.FactoryError) as ctx:
            self.F.seal_oracle({"mission_id": "OAC-011", "oracle_id": "OAC-011", "function": "add_one",
                                "tests_sha256": "a" * 64, "cases": [{"args": [1], "expect": 2}] * 3})
        self.assertIn("ORACLE_ISSUER_NOT_ADMITTED", str(ctx.exception))

    def test_success_does_not_trust_receipt_as_its_own_expectation(self):
        rec = self.receipts.issue(
            mission_id="OAC-011", microtask_id="OAC-011-T1", spec_sha256="a" * 64, tests_sha256="b" * 64,
            oracle_sha256="c" * 64, attempt=1, author="agent-a", impl_msg_id="m1", code_sha256="d" * 64,
            test_result_sha256="e" * 64, oracle_result_sha256="f" * 64, reviewer="agent-b", review_msg_id="m2",
            review_verdict="APPROVE", claim_token_sha256="1" * 64)
        stale = dict(rec)
        expected = {"mission_id": "OAC-011", "microtask_id": "OAC-011-T1", "code_sha256": "0" * 64, "attempt": 1}
        self.assertFalse(self.loop.knowledge_success_allowed({"outcome": "INTEGRATE"}, stale, expected))

    def test_textual_vegeta_accept_still_refused(self):
        from jarvis_v1.minimum import integrity, common
        common.atomic_write_json(Path(self.tmp) / "independent_controls_qualification.json", {
            "qualifier": "VEGETA", "verdict": "ACCEPT_ISOLATED", "scope": ["essential_controls"]})
        with self.assertRaises(integrity.AdmissionRefused) as ctx:
            integrity.independent_qualification_ok()
        self.assertEqual(ctx.exception.reason, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        refused = self.loop.accept_native_review(None, {"verdict": "ACCEPT", "oid": "x"})
        self.assertFalse(refused["accepted"])
        self.assertEqual(self.loop.native_review_status()["gate"], "CLOSED")


class TestFenceAndChart(_State):
    def test_takeover_refuses_live_unexpired_claim_inside_transaction(self):
        from datetime import datetime, timedelta, timezone
        from orchestrator_v1.core.task_queue import TaskQueue
        q = TaskQueue(str(Path(self.tmp) / "q.json"))
        man = self.loop.manifest_for({"mission_id": "MA-002", "title": "t", "goal": "g", "microtasks": [
            {"files_allowed": ["server/jarvis_v1/minimum/generated/register_delta.py"]}]})
        q.submit(man, action="minimum_loop", action_params={"mission_id": "MA-002"})
        q.transition(man["task_id"], "QUEUED")
        claimed = q.claim_next("owner-a", lease_seconds=30)
        token = claimed["dispatch_claim"]["token"]
        q.transition(man["task_id"], "RUNNING", _claim_token=token)
        with self.assertRaises(AssertionError):
            q.transition(man["task_id"], "RUNNING", _expected_claim_token=token, _expected_state="RUNNING",
                         _require_takeover_eligible=True,
                         dispatch_claim={"owner_id": "owner-b", "token": "b" * 32,
                                         "claimed_at": datetime.now(timezone.utc).isoformat(),
                                         "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()})

    def test_ct27_fixture_closed_prefix_without_historical_loader(self):
        path = self.loop.CATALOG_DIR / "prepared" / "CT27_SYNTHETIC_BAR_FIXTURE_V1.json"
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rec["clock"], "UTC_EPOCH_SYNTHETIC_OFFSET_0")
        start = 1893974400
        for cutoff, n in ((start, 0), (start + 900, 1), (start + 3630, 4), (start + 7200, 8)):
            visible = [b for b in rec["bars"] if b["available_at"] <= cutoff]
            self.assertEqual(len(visible), n)
        prepared = json.loads((self.loop.CATALOG_DIR / "prepared" / "CT_SEGMENT_BARSTORE_STRUCT_01.json").read_text(encoding="utf-8"))
        self.assertEqual(prepared["admission_status"], "PREPARED_NOT_ADMITTED")
        self.assertEqual(prepared["fixture"]["source"], "CT27_SYNTHETIC_BAR_FIXTURE_V1.json")
        self.assertFalse(prepared["fixture"]["historical_loader"])

    def test_catalog_reconcile_refuses_changed_rules(self):
        from jarvis_v1.minimum import delegated_planner
        mission = {"mission_id": "MA-901", "goal": "add", "microtasks": [{
            "function": "add_one", "module": "add1", "acceptance_tests": "t",
            "contract": {"signature": "add_one(x: int) -> int", "rules": ["x"]},
            "inputs_outputs": "add_one(x: int) -> int", "allowed_imports": []}]}
        spec = {"mission_id": "MA-901", "goal": "add", "function": "add_one", "module": "add1",
                "tests": "t", "signature": "add_one(x: int) -> int", "rules": ["x non int"], "allowed_imports": []}
        self.assertFalse(delegated_planner.catalog_matches(spec, mission))

    def test_oac011_remains_unadmitted(self):
        rec = json.loads((self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["admission_status"], "PREPARED_NOT_ADMITTED")
        self.assertFalse(rec["execution_authorized"])
        self.assertEqual(rec["source"]["kind"], "IMMUTABLE_DONOR_EVIDENCE")
        self.assertTrue(rec["source"]["source_file_sha256"])
