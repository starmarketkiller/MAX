"""FCC01 tests: Capability Registry, trading action gate, deterministic worker and Mission Factory wired into the loop."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

REF = "def add_one(x):\n    if type(x) is not int:\n        raise TypeError('x')\n    return x + 1\n"
TESTS = "import unittest\nfrom add1 import add_one as f\nclass T(unittest.TestCase):\n    def test_basic(self):\n        self.assertEqual(f(1), 2)\n    def test_type(self):\n        with self.assertRaises(TypeError):\n            f('1')\n    def test_big(self):\n        self.assertEqual(f(123456789012), 123456789013)\n"


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_fcc_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import loop
        self.loop = loop
        self.orig_cat = loop.CATALOG_DIR
        self.cat = Path(self.tmp) / "missions"
        shutil.copytree(self.orig_cat, self.cat)
        loop.CATALOG_DIR = self.cat

    def tearDown(self):
        self.loop.CATALOG_DIR = self.orig_cat
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spec(self, **k):
        s = {"mission_id": "MA-901", "title": "Incremento", "goal": "Funzione di prova della Mission Factory", "module": "add1", "function": "add_one",
             "signature": "add_one(x: int) -> int", "rules": ["x non int -> TypeError", "restituisce x + 1"], "algorithm": ["se type(x) is not int: raise TypeError", "return x + 1"],
             "allowed_imports": [], "tests": TESTS, "reference": REF, "cases": [[0], [-5], [10 ** 12], [True], [1.5]]}
        s.update(k)
        return s


class TestCapabilityRegistry(_State):
    def test_local_demonstrated_agent_required(self):
        from jarvis_v1.minimum import capabilities as C
        m = self.loop.load_catalog()["MA-007"]
        res = C.resolve(m, self.loop.manifest_for(m))
        self.assertIn("LOCAL_STRONG_MINISTRAL3B", res["roles"]["local_code_generation"]["local_agents"])
        self.assertEqual(res["roles"]["confined_tests"]["provided_by"], "deterministic (confine/AppContainer)")
        from orchestrator_v1.core import capability as cap
        reg = json.loads(json.dumps(cap.load_registry()))
        for a in reg["agents"]:
            if a["cost_class"] in ("FREE", "LOCAL_COMPUTE"):
                a["availability"] = "OFFLINE"
        with self.assertRaises(C.CapabilityRefused) as cm:
            C.resolve(m, self.loop.manifest_for(m), registry=reg)
        self.assertEqual(cm.exception.reason, "CAPABILITY_UNAVAILABLE")          # premium agents never count

    def test_trading_action_gate(self):
        from jarvis_v1.minimum import capabilities as C
        for mid, m in self.loop.load_catalog().items():
            C.trading_action_check(m)                                           # no false positive on the real catalog
        bad = json.loads(json.dumps(self.loop.load_catalog()["MA-007"]))
        bad["microtasks"][0]["contract"]["algorithm"].append("chiama OrderSend per aprire un BUY da 0.10 lotti")
        with self.assertRaises(C.CapabilityRefused) as cm:
            C.trading_action_check(bad)
        self.assertEqual(cm.exception.reason, "TRADING_ACTION_BLOCKED")


class TestMissionFactory(_State):
    def test_build_validates_and_hides_oracle(self):
        from jarvis_v1.minimum import mission_factory as F
        m, o, rep = F.build(self.spec())
        self.assertEqual((rep["oracle_cases"], rep["raises"]), (5, 2))
        self.assertIs(m["integration_authorized"], False)
        for bad, msg in ((self.spec(premium_allowed=True), "premium"), (self.spec(reference=REF.replace("x + 1", "x + 2")), "reference fails"),
                         (self.spec(cases=[[123456789012], [0], [1]]), "visible"), (self.spec(allowed_imports=["os"]), "safe set"),
                         (self.spec(mission_id="XX-1"), "mission_id")):
            with self.assertRaises(F.FactoryError) as cm:
                F.build(bad)
            self.assertIn(msg, str(cm.exception))

    def test_trading_spec_gated(self):
        from jarvis_v1.minimum import capabilities as C, mission_factory as F
        m, o, rep = F.build(self.spec(mission_id="TR-901", tags=["trading"]))
        self.assertTrue(m["requires_independent_qualification"] and rep["trading"] and m["integration_authorized"] is False)
        with self.assertRaises(C.CapabilityRefused):
            F.build(self.spec(mission_id="TR-902", tags=["trading"], rules=["apri una posizione long su GOLD"]))

    def test_submit_approval_then_admission(self):
        from jarvis_v1.minimum import integrity, mission_factory as F
        m, o, _ = F.build(self.spec())
        F.write(m, o)
        tid = F.submit(m)
        q = self.loop.queue()
        self.assertEqual(q.get(tid)["state"], "WAITING_APPROVAL")
        rec, tok = integrity.acquire(q)
        self.assertNotEqual(rec and rec["task_id"], tid)                        # nothing runs before approval
        self.loop.decide(tid, True, who="owner@test")
        for r in q.list_by_state("QUEUED"):
            if r["task_id"] != tid:
                q.transition(r["task_id"], "CANCELLED")
        rec, tok = integrity.acquire(q)
        self.assertEqual(rec["task_id"], tid)
        self.assertTrue(integrity.admit(rec, token=tok, mission=self.loop.load_catalog()["MA-901"], stop_requested=False))


class TestDeterministicMission(_State):
    def run_one(self, det):
        from jarvis_v1.minimum import integrity
        f = Path(self.tmp) / "artefatto.txt"
        f.write_text("NEXUS", encoding="utf-8")
        m = {"mission_id": "DT-001", "title": "Verifica hash", "goal": "Hash di un artefatto", "tags": ["evidence"], "deterministic": det(str(f)),
             "integration_authorized": False}
        (self.cat / "factory").mkdir(exist_ok=True)
        (self.cat / "factory" / "DT-001.json").write_text(json.dumps(m), encoding="utf-8")
        q = self.loop.queue()
        man = self.loop.manifest_for(m)
        q.submit(man, action="minimum_loop", action_params={"mission_id": "DT-001", "approved_by": "owner-directive:FCC01",
                                                            "approved_digest": integrity.approval_digest(man, self.loop.load_catalog()["DT-001"])})
        q.transition(man["task_id"], "QUEUED")
        return self.loop.run_mission(), q.get(man["task_id"])

    def test_tier0_no_inference(self):
        from jarvis_v1.minimum import agents
        orig = agents.infer
        agents.infer = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no inference allowed"))
        try:
            res, rec = self.run_one(lambda p: {"action": "check_file_hash", "params": {"path": p, "expected_sha256": hashlib.sha256(b"NEXUS").hexdigest()}})
        finally:
            agents.infer = orig
        self.assertEqual(res["outcome"], "VERIFIED_DETERMINISTIC", res)
        self.assertEqual(rec["state"], "COMPLETED")

    def test_disallowed_action(self):
        res, rec = self.run_one(lambda p: {"action": "apply_approved_backfill", "params": {}})
        self.assertEqual(res["outcome"], "DETERMINISTIC_FAILED")
        self.assertEqual(rec["state"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
