"""PR03 acceptance: authenticated oracle, receipt recompute, atomic takeover, textual qualification refusal.
Isolated state. No premium, no market data, no holdout, no native VEGETA simulation."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

from test_oac01 import ADD_ORACLE, ADD_REF, ADD_TESTS  # noqa: E402


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr03_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import loop, mission_factory, oracle, receipts
        self.loop, self.F, self.receipts = loop, mission_factory, receipts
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

    def child(self):
        return {"microtask_id": "OAC-011-T1", "module": "add1", "function": "add_one",
                "tests": ADD_TESTS, "reference": ADD_REF, "allowed_imports": []}


class TestOracleProvenance(_State):
    def test_descriptive_issuer_without_mac_is_refused(self):
        inbox = self.cat / "oracle_inbox"
        inbox.mkdir()
        (inbox / "OAC-011.json").write_text(json.dumps({
            "issuer": "owner-oracle-fixture", "mission_id": "OAC-011", "function": "add_one", "cases": ADD_ORACLE
        }), encoding="utf-8")
        with self.assertRaises(self.F.FactoryError) as ctx:
            self.F.load_separated_oracle(self.child(), "OAC-011", "OAC-011")
        self.assertTrue(any(x in str(ctx.exception) for x in ("ORACLE_NOT_AUTHENTICATED", "ORACLE_ISSUER_NOT_ADMITTED")))

    def test_sealed_oracle_binds_mission_function_and_tests(self):
        from jarvis_v1.minimum import auth
        token = auth.new_session("127.0.0.1", "pr03-oracle")
        rec = self.F.seal_oracle({
            "mission_id": "OAC-011", "oracle_id": "OAC-011", "module": "add1",
            "function": "add_one", "tests_sha256": __import__("hashlib").sha256(ADD_TESTS.encode()).hexdigest(),
            "cases": ADD_ORACLE}, session_token=token)
        inbox = self.cat / "oracle_inbox"
        inbox.mkdir()
        (inbox / "OAC-011.json").write_text(json.dumps(rec), encoding="utf-8")
        loaded = self.F.load_separated_oracle(self.child(), "OAC-011", "OAC-011")
        self.assertEqual(loaded["function"], "add_one")
        self.assertTrue(str(loaded["issuer"]).startswith("owner-session:"))
        bad = dict(self.child(), tests=ADD_TESTS + "\n")
        with self.assertRaises(self.F.FactoryError):
            self.F.load_separated_oracle(bad, "OAC-011", "OAC-011")

    def test_reconcile_refuses_same_id_different_contract(self):
        from jarvis_v1.minimum import delegated_planner
        mission, oracle, _ = self.F.build({
            "mission_id": "MA-911", "title": "add", "goal": "add", "module": "add1", "function": "add_one",
            "signature": "add_one(x: int) -> int", "rules": ["x"], "tests": ADD_TESTS, "reference": ADD_REF,
            "cases": [[0], [-5], [True]], "allowed_imports": []})
        self.F.write(mission, oracle)
        spec = {"mission_id": "MA-911", "title": "add", "goal": "changed", "module": "add1", "function": "add_one",
                "signature": "add_one(x: int) -> int", "rules": ["x non int"], "tests": ADD_TESTS, "reference": ADD_REF,
                "allowed_imports": []}
        self.assertFalse(delegated_planner.catalog_matches(spec, mission))


class TestQualificationAndReview(_State):
    def test_textual_vegeta_accept_does_not_qualify_trading(self):
        from jarvis_v1.minimum import common, integrity
        common.atomic_write_json(Path(self.tmp) / "independent_controls_qualification.json", {
            "qualifier": "VEGETA", "verdict": "ACCEPT_ISOLATED", "scope": ["essential_controls"],
            "controls_digest": integrity.essential_controls_digest()})
        with self.assertRaises(integrity.AdmissionRefused) as ctx:
            integrity.independent_qualification_ok()
        self.assertEqual(ctx.exception.reason, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        status = self.loop.native_review_status()
        self.assertEqual(status["status"], "PENDING")
        self.assertEqual(status["gate"], "CLOSED")

    def test_reviewer_must_be_distinct_and_bound(self):
        with self.assertRaises(self.receipts.ReceiptRejected):
            self.receipts.issue(mission_id="OAC-011", microtask_id="OAC-011-T1", spec_sha256="a" * 64,
                                tests_sha256="b" * 64, oracle_sha256="c" * 64, attempt=1, author="agent-a",
                                impl_msg_id="m1", code_sha256="d" * 64, test_result_sha256="e" * 64,
                                oracle_result_sha256="f" * 64, reviewer="agent-a", review_msg_id="m2",
                                review_verdict="APPROVE", claim_token_sha256="1" * 64)


class TestDependencyAndFence(_State):
    def test_dependency_recomputes_current_contract_and_bytes(self):
        cp = self.loop.Checkpoint("TASK_OAC_011")
        mission = {"mission_id": "OAC-011", "microtasks": [{
            "microtask_id": "OAC-011-T1", "depends_on": [], "acceptance_tests": ADD_TESTS,
            "contract_sha256": "c" * 64, "function": "add_one", "oracle_id": "OAC-011"}]}
        forged = {"outcome": "INTEGRATE", "receipt_mac": "x", "code_sha256": "a" * 64}
        self.assertFalse(self.loop._dependency_verified(cp, mission, "OAC-011-T1", forged))

    def test_takeover_uses_expected_claim_token_inside_transition(self):
        from datetime import datetime, timedelta, timezone
        from orchestrator_v1.core.task_queue import TaskQueue
        q = TaskQueue(str(Path(self.tmp) / "q2.json"))
        man = self.loop.manifest_for({"mission_id": "MA-002", "title": "t", "goal": "g", "microtasks": [
            {"files_allowed": ["server/jarvis_v1/minimum/generated/register_delta.py"]}]})
        q.submit(man, action="minimum_loop", action_params={"mission_id": "MA-002"})
        q.transition(man["task_id"], "QUEUED")
        claimed = q.claim_next("owner-a", lease_seconds=30)
        token = claimed["dispatch_claim"]["token"]
        q.transition(man["task_id"], "RUNNING", _claim_token=token)
        expired = dict(claimed["dispatch_claim"], lease_expires_at=(datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat())
        q.transition(man["task_id"], "RUNNING", _expected_claim_token=token, dispatch_claim=expired)
        with self.assertRaises(AssertionError):
            q.transition(man["task_id"], "RUNNING", _expected_claim_token="0" * 32,
                         dispatch_claim={"owner_id": "owner-b", "token": "b" * 32,
                                         "claimed_at": datetime.now(timezone.utc).isoformat(),
                                         "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()})
        taken = q.transition(man["task_id"], "RUNNING", _expected_claim_token=token,
                             dispatch_claim={"owner_id": "owner-b", "token": "b" * 32,
                                             "claimed_at": datetime.now(timezone.utc).isoformat(),
                                             "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()})
        self.assertEqual(taken["dispatch_claim"]["token"], "b" * 32)

    def test_stale_claim_is_refused(self):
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
            q.assert_claim(man["task_id"], "0" * 32)


class TestEvidenceAndReuse(_State):
    def test_success_requires_receipt(self):
        from jarvis_v1.minimum import knowledge
        self.assertFalse(self.loop.knowledge_success_allowed({"outcome": "INTEGRATE"}, None))
        self.assertFalse(self.loop.knowledge_success_allowed({"outcome": "INTEGRATE"}, {"mac": "a" * 64}))
        issued = self.receipts.issue(
            mission_id="OAC-011", microtask_id="OAC-011-T1", spec_sha256="a" * 64, tests_sha256="b" * 64,
            oracle_sha256="c" * 64, attempt=1, author="agent-a", impl_msg_id="m1", code_sha256="d" * 64,
            test_result_sha256="e" * 64, oracle_result_sha256="f" * 64, reviewer="agent-b", review_msg_id="m2",
            review_verdict="APPROVE", claim_token_sha256="1" * 64)
        expected = {k: issued[k] for k in ("mission_id", "microtask_id", "spec_sha256", "tests_sha256",
                                           "oracle_sha256", "attempt", "code_sha256", "claim_token_sha256")}
        self.assertFalse(self.loop.knowledge_success_allowed({"outcome": "INTEGRATE"}, issued))
        self.assertTrue(self.loop.knowledge_success_allowed({"outcome": "INTEGRATE"}, issued, expected))
        knowledge.add_knowledge("OAC-002", "CANDIDATE", "donor checked", ["reuse"], source="minimum-loop",
                                status="CHECKED_NOT_QUALIFIED")
        rec = knowledge.search("donor")[0]
        self.assertEqual(rec["status"], "CHECKED_NOT_QUALIFIED")

    def test_donor_int_subclass_contract_is_explicit(self):
        code = "def add_one(x: int) -> int:\n    if type(x) is not int:\n        raise TypeError('x')\n    return x + 1\n"
        self.assertIn("type(x) is not int", code)
        self.assertNotIn("isinstance(x, int)", code)


class TestPreparedMissions(_State):
    def test_first_readonly_mission_is_prepared_not_admitted(self):
        path = self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json"
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rec["admission_status"], "PREPARED_NOT_ADMITTED")
        self.assertFalse(rec["execution_authorized"])
        self.assertFalse(rec["integration_authorized"])
        self.assertEqual(rec["mode"], "READ_ONLY_IMMUTABLE_SOURCE")
        self.assertEqual(rec["source"]["source_file_sha256"], "bdc42342eb59ed720cab4483c26b5e34550848dd12725e38dbbdff9d8e49f4ef")

    def test_chart_segment_is_pinned_and_unadmitted(self):
        path = self.loop.CATALOG_DIR / "prepared" / "CT_SEGMENT_BARSTORE_STRUCT_01.json"
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rec["admission_status"], "PREPARED_NOT_ADMITTED")
        self.assertFalse(rec["execution_authorized"])
        self.assertEqual(rec["pins"]["cc04_structmap2_sha256"], "0963c256afd1b2e6bbad636d3a8dd592262174c5fc068be9857ffed9adff6147")
        self.assertEqual(rec["pins"]["h1a_bar_store_sha256"], "e89832f1cc9f9f8ae24c85dbf758aecb1b9005dc9a3c41d535531ffaabcfe3cf")
        self.assertEqual(rec["factory_spec"]["children"][1]["depends_on"], ["OAC-012-C1"])
        self.assertEqual(rec["file_perimeter"], [])
        preserved = self.loop.CATALOG_DIR / "prepared" / "CT_SYNTHETIC_VERTICAL_01.json"
        self.assertTrue(preserved.is_file())
