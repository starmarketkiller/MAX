"""OAC-002 recovery: reuse the verified OAC-001 add_one donor. No new inference before donor verification."""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

DONOR_PATH = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OAC01_EVIDENCE\state\candidates\minimum-loop\OAC-001.OAC-001-C1.json")
DONOR_SHA = "54a52eb9d6b1000e960564a73728126a5cd3187f5311a1fe9b7a211d2a3a9967"
ADD_TESTS = (
    "import unittest\nfrom add1b import add_one as f\nclass T(unittest.TestCase):\n"
    "    def test_basic(self):\n        self.assertEqual(f(1), 2)\n"
    "    def test_type(self):\n        with self.assertRaises(TypeError):\n            f('1')\n"
    "    def test_bool(self):\n        with self.assertRaises(TypeError):\n            f(True)\n"
    "    def test_fraction(self):\n        with self.assertRaises(TypeError):\n            f(1.5)\n"
)
ORACLE = [
    {"args": [0], "expect": 1},
    {"args": [-5], "expect": -4},
    {"args": [10 ** 12], "expect": 10 ** 12 + 1},
    {"args": [True], "raises": "TypeError"},
    {"args": [1.5], "raises": "TypeError"},
    {"args": [False], "raises": "TypeError"},
]


def main():
    out = Path(os.environ.get("OAC_PR02_OUT") or (Path(tempfile.gettempdir()) / "oac_pr02_recovery"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    state.mkdir(exist_ok=True)
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.time()
    rec = json.loads(DONOR_PATH.read_text(encoding="utf-8"))
    code = rec["code"]
    sha = hashlib.sha256(code.encode()).hexdigest()
    provenance = {
        "donor_path": str(DONOR_PATH),
        "recorded_sha256": rec.get("code_sha256"),
        "computed_sha256": sha,
        "expected_sha256": DONOR_SHA,
        "tests_passed": rec.get("tests_passed"),
        "oracle_passed": rec.get("oracle_passed"),
        "contract_sha256": rec.get("contract_sha256"),
        "compatible": sha == DONOR_SHA == rec.get("code_sha256") and "bool" in code and rec.get("tests_passed") and rec.get("oracle_passed"),
    }
    if not provenance["compatible"]:
        report = {"outcome": "DONOR_REJECTED", "provenance": provenance, "premium_calls": 0, "inferences": 0}
        (out / "recovery_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(json.dumps(report, indent=1))
        return 2

    from jarvis_v1.minimum import confine, knowledge, policy, common

    policy.record_verified(
        {"spec_sha256": rec.get("spec_sha256"), "tests_sha256": rec.get("tests_sha256"),
         "oracle_sha256": rec.get("oracle_sha256"), "contract_sha256": rec.get("contract_sha256"),
         "function": "add_one"},
        code, "OAC-001", "INTEGRATE")
    donor = policy.donor_verified("add_one", ["bool non e' int: type(x) is int"])
    contract = {
        "signature": "add_one(x: int) -> int",
        "rules": ["x non int -> TypeError", "bool non e' int: type(x) is int", "True e False sollevano TypeError"],
    }
    qual = confine.qualification()
    tests = confine.run_tests("add1b", donor["code"], ADD_TESTS) if qual.get("all_six") else {"executed": False, "refused": "CONFINEMENT_NOT_QUALIFIED"}
    oracle = confine.run_oracle("add1b", donor["code"], {"mission_id": "OAC-002", "module": "add1b", "function": "add_one", "cases": ORACLE}) if tests.get("passed") else {"passed": False}
    review = {
        "reviewer": "agent-a",
        "author": "donor:OAC-001-C1",
        "verdict": "APPROVE" if tests.get("passed") and oracle.get("passed") and "bool" in donor["code"] else "REQUEST_CHANGES",
        "contract": contract,
        "code_sha256": donor["code_sha256"],
        "independent_of_author": True,
        "native_vegeta": {"status": "PENDING", "gate": "CLOSED"},
    }
    outcome = "CHECKED_NOT_QUALIFIED" if review["verdict"] == "APPROVE" else "RECOVERY_FAILED"
    if outcome == "CHECKED_NOT_QUALIFIED":
        knowledge.add_knowledge(
            "OAC-002", "CANDIDATE",
            "add_one donatore OAC-001-C1 ricontrollato sul contratto bool/int; nessuna qualificazione senza receipt.",
            ["utility", "reuse"], source="minimum-loop", sha256=donor["code_sha256"], status=outcome,
            revision=2, function="add_one", code_sha256=donor["code_sha256"],
            contract_sha256=common.sha256_text(json.dumps(contract, sort_keys=True)))
    report = {
        "outcome": outcome,
        "provenance": provenance,
        "donor_sha256": donor["code_sha256"],
        "contract": contract,
        "confinement": {"all_six": bool(qual.get("all_six"))},
        "tests": {k: tests.get(k) for k in ("executed", "passed", "refused", "summary")},
        "oracle": {k: oracle.get(k) for k in ("executed", "passed", "cases", "mismatches", "refused")},
        "review": review,
        "inferences": 0,
        "premium_calls": 0,
        "owner_interventions": 0,
        "wall_s": round(time.time() - t0, 2),
        "native_review": review["native_vegeta"],
    }
    (out / "recovery_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if outcome == "CHECKED_NOT_QUALIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
