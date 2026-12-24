"""OAC-01 acceptance tests. Isolated state. No premium, no market data, no holdout, no canonical promotion.
Real local inference is exercised by T05/T06 when Ollama is reachable; the other cases are deterministic."""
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

ADD_REF = "def add_one(x):\n    if type(x) is not int:\n        raise TypeError('x')\n    return x + 1\n"
ADD_TESTS = ("import unittest\nfrom add1 import add_one as f\nclass T(unittest.TestCase):\n    def test_basic(self):\n        self.assertEqual(f(1), 2)\n"
             "    def test_type(self):\n        with self.assertRaises(TypeError):\n            f('1')\n")
ADD_ORACLE = [{"args": [0], "expect": 1}, {"args": [-5], "expect": -4}, {"args": [10 ** 12], "expect": 10 ** 12 + 1},
              {"args": [True], "raises": "TypeError"}, {"args": [1.5], "raises": "TypeError"}]
SUB_REF = ADD_REF.replace("add_one", "sub_one").replace("x + 1", "x - 1")
SUB_TESTS = ADD_TESTS.replace("add1", "sub1").replace("add_one", "sub_one").replace("f(1), 2", "f(1), 0")
SUB_ORACLE = [{"args": [0], "expect": -1}, {"args": [-5], "expect": -6}, {"args": [10 ** 12], "expect": 10 ** 12 - 1},
              {"args": [True], "raises": "TypeError"}, {"args": [1.5], "raises": "TypeError"}]


def child(mid, module, fn, ref, tests, oracle, depends=None):
    return {"microtask_id": mid, "module": module, "function": fn, "signature": "%s(x: int) -> int" % fn,
            "rules": ["x non int -> TypeError"], "algorithm": ["controlla il tipo"], "allowed_imports": [],
            "tests": tests, "reference": ref, "oracle_cases": oracle, "oracle_source": "oac01-independent-fixture",
            "depends_on": depends or []}


def dag_spec():
    return {"mission_id": "OAC-001", "title": "Due utility dipendenti", "goal": "add_one poi sub_one",
            "tags": ["engineering"], "premium_allowed": False, "integration_authorized": False,
            "children": [child("OAC-001-C1", "add1", "add_one", ADD_REF, ADD_TESTS, ADD_ORACLE),
                         child("OAC-001-C2", "sub1", "sub_one", SUB_REF, SUB_TESTS, SUB_ORACLE, ["OAC-001-C1"])]}


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_oac01_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import loop, mission_factory, oracle
        self.loop, self.F = loop, mission_factory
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


class TestAdmissionAndDag(_State):
    def test_t02_dag_order_and_cycle_refused(self):
        admitted = self.F.admit_spec(dag_spec())
        self.assertEqual([c["microtask_id"] for c in admitted["children"]], ["OAC-001-C1", "OAC-001-C2"])
        order = self.loop._dependency_order([
            {"microtask_id": "OAC-001-C2", "depends_on": ["OAC-001-C1"]},
            {"microtask_id": "OAC-001-C1", "depends_on": []}])
        self.assertEqual([m["microtask_id"] for m in order], ["OAC-001-C1", "OAC-001-C2"])
        bad = dag_spec()
        bad["children"][0]["depends_on"] = ["OAC-001-C2"]
        with self.assertRaises(self.F.FactoryError):
            self.F.admit_spec(bad)

    def test_t01_knowledge_provenance(self):
        from jarvis_v1.minimum import knowledge
        knowledge.add_knowledge("OAC-001", "SUCCESS", "add_one verificata", ["utility"], source="minimum-loop",
                                sha256="a" * 64, status="INTEGRATE", revision=1, next_eligible="OAC-002")
        rec = knowledge.search("add_one")[0]
        self.assertEqual(rec["source"], "minimum-loop")
        self.assertEqual(rec["sha256"], "a" * 64)
        self.assertEqual(rec["status"], "INTEGRATE")
        self.assertEqual(rec["revision"], 1)
        knowledge.add_knowledge("OAC-001", "SUCCESS", "sub_one verificata", ["utility"], source="minimum-loop",
                                sha256="b" * 64, status="INTEGRATE", revision=1, microtask_id="OAC-001-C2",
                                function="sub_one", code_sha256="c" * 64, contract_sha256="d" * 64)
        hits = {r.get("function"): r for r in knowledge.search("verificata")}
        self.assertIn("sub_one", hits)
        self.assertEqual(hits["sub_one"]["microtask_id"], "OAC-001-C2")
        self.assertEqual(hits["sub_one"]["code_sha256"], "c" * 64)

    def test_malformed_inbox_isolated_without_build(self):
        from jarvis_v1.minimum import auth, delegation, delegated_planner
        inbox = self.cat / "factory_inbox"
        inbox.mkdir()
        (inbox / "bad.json").write_text("{not json", encoding="utf-8")
        token = auth.new_session("127.0.0.1", "oac")
        rec = delegation.issue(token, {"objectives": ["utility"], "departments": ["engineering"],
                                       "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "knowledge", "mission_factory"],
                                       "repositories": ["NEXUS_FCC01"], "mission_patterns": ["OAC-*"],
                                       "file_globs": ["server/jarvis_v1/minimum/generated/add1.py"],
                                       "resources": {"max_ram_gb": 6, "max_missions": 2, "max_inferences_per_mission": 20},
                                       "duration_s": 600, "premium_budget_eur": 0})
        built = delegated_planner._inbox(rec)
        self.assertEqual(built, [])
        self.assertFalse((inbox / "bad.json").exists())
        self.assertTrue(list(inbox.glob("bad.json.rejected*")))
        self.assertFalse((self.cat / "factory" / "OAC-001.json").exists())

    def test_pre_admission_does_not_execute_reference(self):
        from jarvis_v1.minimum import auth, delegation, delegated_planner
        marker = Path(self.tmp) / "HOSTILE_MARKER"
        spec = dag_spec()
        spec["children"][0]["reference"] = "open(r'%s','w').write('pwn')\n" % marker.as_posix() + ADD_REF
        inbox = self.cat / "factory_inbox"
        inbox.mkdir()
        (inbox / "OAC-001.json").write_text(json.dumps(spec), encoding="utf-8")
        token = auth.new_session("127.0.0.1", "oac")
        rec = delegation.issue(token, {"objectives": ["utility"], "departments": ["engineering"],
                                       "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "knowledge", "mission_factory"],
                                       "repositories": ["NEXUS_FCC01"], "mission_patterns": ["MA-*"],
                                       "file_globs": ["server/jarvis_v1/minimum/generated/add1.py"],
                                       "resources": {"max_ram_gb": 6, "max_missions": 2, "max_inferences_per_mission": 20},
                                       "duration_s": 600, "premium_budget_eur": 0})
        delegated_planner._inbox(rec)
        self.assertFalse(marker.exists())
        self.assertFalse((self.cat / "oracles" / "OAC-001.json").exists())
        self.assertFalse((self.cat / "oracles" / "OAC-001-C1.json").exists())

    def test_duplicate_inbox_reconciles_without_rebuild(self):
        from jarvis_v1.minimum import auth, delegation, delegated_planner
        mission, oracle, _ = self.F.build({"mission_id": "MA-901", "title": "add", "goal": "add", "module": "add1", "function": "add_one",
                                           "signature": "add_one(x: int) -> int", "rules": ["x"], "tests": ADD_TESTS, "reference": ADD_REF,
                                           "cases": [[0], [-5], [True]], "allowed_imports": []})
        self.F.write(mission, oracle)
        inbox = self.cat / "factory_inbox"
        inbox.mkdir()
        (inbox / "MA-901.json").write_text(json.dumps({"mission_id": "MA-901", "title": "add", "goal": "add", "module": "add1",
                                                       "function": "add_one", "signature": "add_one(x: int) -> int", "rules": ["x non int"],
                                                       "tests": ADD_TESTS, "reference": ADD_REF,
                                                       "allowed_imports": []}), encoding="utf-8")
        token = auth.new_session("127.0.0.1", "oac")
        rec = delegation.issue(token, {"objectives": ["utility"], "departments": ["engineering"],
                                       "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "knowledge", "mission_factory"],
                                       "repositories": ["NEXUS_FCC01"], "mission_patterns": ["MA-9*"],
                                       "file_globs": ["server/jarvis_v1/minimum/generated/add1.py"],
                                       "resources": {"max_ram_gb": 6, "max_missions": 2, "max_inferences_per_mission": 20},
                                       "duration_s": 600, "premium_budget_eur": 0})
        before = (self.cat / "factory" / "MA-901.json").read_text(encoding="utf-8")
        built = delegated_planner._inbox(rec)
        self.assertEqual(built, ["MA-901"])
        self.assertEqual((self.cat / "factory" / "MA-901.json").read_text(encoding="utf-8"), before)
        self.assertTrue(list(inbox.glob("MA-901.json.processed*")))

    def test_untrusted_build_requires_independent_oracle_and_no_host_marker(self):
        marker = Path(self.tmp) / "HOSTILE_MARKER"
        spec = {"mission_id": "MA-903", "title": "add", "goal": "add", "module": "add1", "function": "add_one",
                "signature": "add_one(x: int) -> int", "rules": ["x non int -> TypeError"], "tests": ADD_TESTS,
                "reference": "open(r'%s','w').write('pwn')\n" % marker.as_posix() + ADD_REF,
                "allowed_imports": []}
        with self.assertRaises(self.F.FactoryError):
            self.F.build_untrusted(spec)
        self.assertFalse(marker.exists())
        missing = dict(spec, reference=ADD_REF)
        with self.assertRaises(self.F.FactoryError) as ctx:
            self.F.build_untrusted(missing)
        self.assertIn("ORACLE_NOT_INDEPENDENT", str(ctx.exception))
        embedded = dict(missing, oracle_cases=ADD_ORACLE)
        with self.assertRaises(self.F.FactoryError) as ctx2:
            self.F.build_untrusted(embedded)
        self.assertIn("ORACLE_NOT_SEPARATED", str(ctx2.exception))
        later = dag_spec()
        for ch in later["children"]:
            ch.pop("oracle_cases", None)
            ch.pop("oracle_source", None)
        later["children"][1]["reference"] = "import sys\n" + SUB_REF
        called = {"n": 0}
        orig = self.F._confine_reference
        def boom(child):
            called["n"] += 1
            return orig(child)
        self.F._confine_reference = boom
        try:
            with self.assertRaises(self.F.FactoryError) as ctx3:
                self.F.build_untrusted(later)
            self.assertIn("REFERENCE_STATIC_POLICY", str(ctx3.exception))
            self.assertEqual(called["n"], 0)
        finally:
            self.F._confine_reference = orig


class TestPolicyReviewRecovery(_State):
    def test_t09_t10_reuse_requires_success_and_same_contract(self):
        from jarvis_v1.minimum import policy
        d = {"spec_sha256": "a" * 64, "tests_sha256": "b" * 64, "oracle_sha256": "c" * 64, "contract_sha256": "d" * 64}
        policy.record_verified(d, "def f():\n    return 1\n", "OAC-001", "QUARANTINE")
        self.assertIsNone(policy.reuse_verified(d))
        policy.record_verified(d, "def f():\n    return 1\n", "OAC-001", "INTEGRATE")
        self.assertEqual(policy.reuse_verified(d)["code"], "def f():\n    return 1\n")
        self.assertIsNone(policy.reuse_verified(dict(d, contract_sha256="e" * 64)))
        from jarvis_v1.minimum import candidates
        self.assertEqual(candidates.contract_key("OAC-001", "OAC-001-C1", "d" * 64), "OAC-001." + "d" * 16)
        self.assertNotEqual(candidates.contract_key("OAC-001", "OAC-001-C1", "d" * 64),
                            candidates.contract_key("OAC-001", "OAC-001-C1", "e" * 64))
        policy.record_verified(dict(d, function="add_one"), "def add_one(x):\n    if not isinstance(x, int) or isinstance(x, bool):\n        raise TypeError('x')\n    return x + 1\n",
                               "OAC-001", "INTEGRATE")
        donor = policy.donor_verified("add_one", ["bool non e' int"])
        self.assertIsNotNone(donor)
        self.assertIn("bool", donor["code"])
        self.assertIsNone(policy.donor_verified("sub_one", ["bool non e' int"]))

    def test_t11_self_approval_rejected(self):
        from jarvis_v1.minimum import receipts
        with self.assertRaises(receipts.ReceiptRejected):
            receipts.issue(mission_id="OAC-001", microtask_id="OAC-001-C1", spec_sha256="a" * 64, tests_sha256="b" * 64,
                           oracle_sha256="c" * 64, attempt=1, author="agent-a", impl_msg_id="m1", code_sha256="d" * 64,
                           test_result_sha256="e" * 64, oracle_result_sha256="f" * 64, reviewer="agent-a",
                           review_msg_id="m2", review_verdict="APPROVE", claim_token_sha256="1" * 64)

    def test_t12_contradictory_review_is_incompatible(self):
        from jarvis_v1.minimum import policy
        out = policy.review_against_spec({"verdict": "REQUEST_CHANGES", "issues": [{"problem": "x"}]}, True, True)
        self.assertTrue(out["incompatible"])
        self.assertTrue(policy.review_against_spec({"verdict": "APPROVE", "issues": [{"problem": "rimuovere guard bool"}]}, True, True)["incompatible"])
        self.assertFalse(policy.review_against_spec({"verdict": "APPROVE"}, True, True)["incompatible"])
        self.assertFalse(policy.review_against_spec({"verdict": "REQUEST_CHANGES", "counterexample": "f(True) accepted"}, True, True)["incompatible"])
        self.assertTrue(policy.counterexample_blocks({"counterexample": "f(True) accepted"}, {"passed": False}))

    def test_t13_counterexample_blocks_green_tests(self):
        from jarvis_v1.minimum import policy
        self.assertTrue(policy.counterexample_blocks({"counterexample": "f(2) != 3"}, {"passed": False}))
        self.assertFalse(policy.counterexample_blocks({"verdict": "APPROVE"}, {"passed": True}))

    def test_t14_failed_dependency_blocks_descendant(self):
        order = self.loop._dependency_order([
            {"microtask_id": "C1", "depends_on": []},
            {"microtask_id": "C2", "depends_on": ["C1"]}])
        deps = {"C1": {"outcome": "QUARANTINE"}}
        blocked = [d for d in order[1]["depends_on"] if (deps.get(d) or {}).get("outcome") not in ("INTEGRATE", "VERIFIED_TRAINING")]
        self.assertEqual(blocked, ["C1"])
        cp = self.loop.Checkpoint("TASK_OAC_001")
        mission = {"mission_id": "OAC-001", "microtasks": [
            {"microtask_id": "OAC-001-C1", "depends_on": []},
            {"microtask_id": "OAC-001-C2", "depends_on": ["OAC-001-C1"]}]}
        forged = {"outcome": "INTEGRATE", "receipt_mac": "forged", "code_sha256": "a" * 64}
        self.assertFalse(self.loop._dependency_verified(cp, mission, "OAC-001-C1", forged))

    def test_t04_restart_keeps_child_identity(self):
        cp = self.loop.Checkpoint("TASK_OAC_001")
        cp.data["state"] = {"dependency_receipts": {"OAC-001-C1": {"outcome": "INTEGRATE", "receipt_mac": "abc"}}}
        self.loop._activate_child_state(cp, "OAC-001-C1")
        cp.data["state"]["attempt"] = 2
        cp.data["state"]["code"] = ADD_REF
        cp.save()
        again = self.loop.Checkpoint("TASK_OAC_001")
        self.loop._activate_child_state(again, "OAC-001-C1")
        self.assertEqual(again.data["state"]["attempt"], 2)
        self.assertEqual(again.data["state"]["dependency_receipts"]["OAC-001-C1"]["receipt_mac"], "abc")
        self.loop._activate_child_state(again, "OAC-001-C2")
        self.assertNotEqual(again.data["state"].get("code"), ADD_REF)
        self.assertEqual(again.data["state"]["dependency_receipts"]["OAC-001-C1"]["outcome"], "INTEGRATE")

    def test_t19_t23_evidence_and_no_fake_native_reviewer(self):
        status = self.loop.native_review_status()
        self.assertEqual(status["status"], "PENDING")
        self.assertIsNone(status["verdict"])
        from jarvis_v1.minimum import common
        common.atomic_write_json(Path(self.tmp) / "independent_controls_qualification.json",
                                 {"qualifier": "VEGETA", "verdict": "ACCEPT", "scope": ["essential_controls"]})
        status = self.loop.native_review_status()
        self.assertEqual(status["status"], "PENDING")
        self.assertEqual(status["gate"], "CLOSED")
        self.assertIsNone(status["verdict"])

    def test_t03_unauthorized_child_file_is_outside_perimeter(self):
        from jarvis_v1.minimum import auth, delegation, delegated_planner
        token = auth.new_session("127.0.0.1", "oac")
        rec = delegation.issue(token, {"objectives": ["utility"], "departments": ["engineering"],
                                       "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "knowledge"],
                                       "repositories": ["NEXUS_FCC01"], "mission_patterns": ["OAC-*"],
                                       "file_globs": ["server/jarvis_v1/minimum/generated/add1.py"],
                                       "resources": {"max_ram_gb": 6, "max_missions": 2, "max_inferences_per_mission": 20},
                                       "duration_s": 600, "premium_budget_eur": 0})
        mission = {"mission_id": "OAC-001", "tags": [], "integration_authorized": True,
                   "microtasks": [{"files_allowed": ["server/jarvis_v1/minimum/generated/add1.py"], "allowed_imports": [],
                                   "budget": {"implementation_attempts": 1, "review_rounds": 1}},
                                  {"files_allowed": ["server/jarvis_v1/minimum/generated/sub1.py"], "allowed_imports": [],
                                   "budget": {"implementation_attempts": 1, "review_rounds": 1}}]}
        self.assertEqual(delegated_planner.child_perimeter(rec, mission), "FILE_NOT_DELEGATED:server/jarvis_v1/minimum/generated/sub1.py")
        incomplete = {"mission_id": "OAC-001", "microtasks": [
            {"microtask_id": "OAC-001-C1", "function": "add_one", "files_allowed": ["server/jarvis_v1/minimum/generated/add1.py"],
             "acceptance_tests": ADD_TESTS, "allowed_imports": [], "depends_on": []},
            {"microtask_id": "OAC-001-C2", "function": "sub_one", "files_allowed": ["../secret.py"],
             "acceptance_tests": SUB_TESTS, "allowed_imports": [], "depends_on": ["OAC-001-C1"]}]}
        self.assertTrue(str(self.loop._consume_admission(incomplete)).startswith("FILE_NOT_ALLOWED"))

    def test_t16_unrelated_staged_file_refused(self):
        import subprocess
        repo = Path(self.tmp) / "repo"
        repo.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"] + list(a),
                                      capture_output=True, text=True)
        g("init", "-q")
        (repo / "README").write_text("x", encoding="utf-8")
        g("add", "README")
        g("commit", "-q", "-m", "init")
        (repo / "UNRELATED.txt").write_text("no", encoding="utf-8")
        g("add", "UNRELATED.txt")
        os.environ["NEXUS_MIN_REPO"] = str(repo)
        try:
            import importlib
            from jarvis_v1.minimum import loop
            importlib.reload(loop)
            rc, staged = loop._git("diff", "--cached", "--name-only")
            self.assertEqual(rc, 0)
            self.assertIn("UNRELATED.txt", staged)
            allowed = {"server/jarvis_v1/minimum/generated/add1.py"}
            unrelated = [p.replace("\\", "/") for p in staged.splitlines() if p.strip() and p.replace("\\", "/") not in allowed]
            self.assertEqual(unrelated, ["UNRELATED.txt"])
        finally:
            os.environ.pop("NEXUS_MIN_REPO", None)
            import importlib
            from jarvis_v1.minimum import loop
            importlib.reload(loop)

    def test_t22_stale_claim_does_not_unlock_dependency(self):
        cp = self.loop.Checkpoint("TASK_OAC_001")
        mission = {"mission_id": "OAC-001", "microtasks": [{"microtask_id": "OAC-001-C1", "depends_on": []}]}
        self.assertFalse(self.loop._dependency_verified(cp, mission, "OAC-001-C1",
                                                        {"outcome": "INTEGRATE", "receipt_mac": None, "code_sha256": "a" * 64}))

    def test_t18_stop_blocks_admission(self):
        from jarvis_v1.minimum import common, integrity
        (Path(self.tmp) / "STOP").write_text("x", encoding="utf-8")
        man = {"premium_allowed": False, "task_id": "TASK_OAC_001"}
        mission = {"mission_id": "OAC-001", "microtasks": []}
        with self.assertRaises(integrity.AdmissionRefused) as ctx:
            integrity.admit({"task_id": "TASK_OAC_001", "action": "minimum_loop",
                             "dispatch_claim": {"token": "t", "lease_expires_at": "2099-01-01T00:00:00+00:00"},
                             "manifest": man, "action_params": {"approved_by": "owner", "approved_digest": integrity.approval_digest(man, mission)}},
                            token="t", mission=mission, stop_requested=common.stop_requested())
        self.assertEqual(ctx.exception.reason, "STOP_PRESENT")
        with self.assertRaises(common.Stopped):
            self.loop._effect_guard()


@unittest.skipUnless(os.environ.get("OAC_REAL_INFERENCE") == "1", "real local inference demonstration")
class TestRealLocalCycle(_State):
    def test_t05_t06_real_team_and_inference(self):
        from jarvis_v1.minimum import agents
        res = agents.infer("agent-a", "Rispondi solo con la parola OK.", timeout=120, num_predict=16)
        self.assertTrue(res.get("success"), res)
        self.assertTrue(res.get("response_text"))
        self.assertNotIn("premium", json.dumps(res).lower())
