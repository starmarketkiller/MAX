"""MINIMUM-AUTONOMY-03 tests: Jarvis orchestration policy (decomposition, deterministic capabilities, model choice and
agent switch, reviews incompatible with the specification, automatic lessons, inference cache) and its integration in
run_microtask, with scripted inference and a host-side test runner (no Ollama, no AppContainer needed)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

MA002_REF = '''import re


def parse_register_delta(text):
    if not isinstance(text, str):
        raise TypeError("text")
    text = text.lstrip("\\ufeff")
    lines = text.splitlines()
    title = None
    rest = text
    for i, line in enumerate(lines):
        if line.strip():
            if line.startswith("# "):
                title = line[2:].strip()
                rest = "\\n".join(lines[i + 1:])
            break
    pat = re.compile(r"\\d{4}-\\d{2}-\\d{2}")
    m = (pat.search(title) if title else None) or pat.search(rest)
    c = re.search(r"certified.{0,40}?(\\d+)/100", text, re.IGNORECASE | re.DOTALL)
    return {"title": title, "date": m.group(0) if m else None, "certified": int(c.group(1)) if c else None,
            "summary": " ".join(rest.split())[:240]}
'''
MA002_WRONG = MA002_REF.replace('raise TypeError("text")', 'return None')   # fails only test_type


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_ma3_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestDecomposition(_State):
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import loop, policy
        self.policy = policy
        self.mt = loop.load_catalog()["MA-002"]["microtasks"][0]
        self.mission = loop.load_catalog()["MA-002"]

    def test_stages_are_cumulative_and_end_with_full_suite(self):
        names = [m for _, m in self.policy.test_methods(self.mt["acceptance_tests"])]
        stages = self.policy.decompose(self.mt)
        self.assertEqual(stages[-1], None)
        self.assertEqual(stages[0], names[:2])
        for a, b in zip(stages, stages[1:-1]):
            self.assertTrue(set(a) < set(b))

    def test_selection_keeps_kept_methods_byte_identical(self):
        src = self.mt["acceptance_tests"]
        sub = self.policy.select_tests(src, ["test_basic", "test_type"])
        self.assertEqual([m for _, m in self.policy.test_methods(sub)], ["test_basic", "test_type"])
        import ast
        full = {f.name: ast.get_source_segment(src, f) for c in ast.parse(src).body if isinstance(c, ast.ClassDef) for f in c.body}
        part = {f.name: ast.get_source_segment(sub, f) for c in ast.parse(sub).body if isinstance(c, ast.ClassDef) for f in c.body}
        for k in part:
            self.assertEqual(part[k], full[k])
        self.assertEqual(self.policy.select_tests(src, None), src)

    def test_complexity_prior_quarantine_forces_decomposition(self):
        from jarvis_v1.minimum import knowledge
        cx0 = self.policy.complexity(self.mission, self.mt)
        knowledge.add_failure("MA-002", "X", "parse_register_delta in quarantena: ATTEMPTS_EXHAUSTED.")
        cx1 = self.policy.complexity(self.mission, self.mt)
        self.assertEqual(cx1["prior_quarantines"], 1)
        self.assertTrue(cx1["decompose"])
        self.assertEqual(cx1["score"], cx0["score"] + 4)


class TestDeterministicCapabilities(_State):
    def test_precheck(self):
        from jarvis_v1.minimum import policy
        spec = {"function": "f"}
        self.assertEqual(policy.precheck("def f(x):\n    return x\n", spec), [])
        self.assertTrue(policy.precheck("def g(x):\n    return x\n", spec)[0].startswith("FUNZIONE_MANCANTE"))
        self.assertTrue(policy.precheck("def f(:\n", spec)[0].startswith("SYNTAX_ERROR"))
        self.assertTrue(any(p.startswith("CHIAMATA_AL_LIVELLO_MODULO") for p in policy.precheck("def f():\n    pass\nf()\n", spec)))

    def test_verified_reuse_requires_identical_digests(self):
        from jarvis_v1.minimum import policy
        d = {"spec_sha256": "a" * 64, "tests_sha256": "b" * 64, "oracle_sha256": "c" * 64}
        policy.record_verified(d, "def f():\n    return 1\n", "MA-X", "INTEGRATE")
        self.assertEqual(policy.reuse_verified(d)["code"], "def f():\n    return 1\n")
        self.assertIsNone(policy.reuse_verified(dict(d, tests_sha256="d" * 64)))
        self.assertIsNone(policy.reuse_verified(dict(d, oracle_sha256="0" * 64)))


class TestModelChoice(_State):
    L = [("agent-a", "m1"), ("agent-a", "m2"), ("agent-b", "m3")]

    def test_switch_after_stagnation(self):
        from jarvis_v1.minimum import policy
        h = [{"implementer_attempt": True, "rung": 0, "failure_signature": "AssertionError x"},
             {"implementer_attempt": True, "rung": 0, "failure_signature": "AssertionError x"}]
        self.assertEqual(policy.choose_implementer(h, self.L)[:3], ("agent-a", "m2", 1))
        h += [{"implementer_attempt": True, "rung": 1, "inference_error": "TIMEOUT"}, {"implementer_attempt": True, "rung": 1, "inference_error": "TIMEOUT"}]
        self.assertEqual(policy.choose_implementer(h, self.L)[:3], ("agent-b", "m3", 2))

    def test_no_switch_while_making_progress(self):
        from jarvis_v1.minimum import policy
        h = [{"implementer_attempt": True, "rung": 0, "failure_signature": "A"},
             {"implementer_attempt": True, "rung": 0, "failure_signature": "B"},
             {"implementer_attempt": True, "rung": 0, "verified_stage": 1},
             {"implementer_attempt": True, "rung": 0, "failure_signature": "C"}]
        self.assertEqual(policy.choose_implementer(h, self.L)[2], 0)
        # patches (implementer_attempt False) never move the ladder
        self.assertEqual(policy.choose_implementer([{"rung": 0, "failure_signature": "A"}] * 5, self.L)[2], 0)

    def test_rank_models_from_measured_outcomes(self):
        from jarvis_v1.minimum import policy
        for _ in range(6):
            policy.record_attempt("agent-a", "m2", "M", True)
            policy.record_attempt("agent-a", "m1", "M", False)
        self.assertEqual(policy.rank_models(self.L)[0], ("agent-a", "m2"))
        self.assertEqual(policy.rank_models(self.L, stats={})[0], ("agent-a", "m1"))   # unmeasured: default order


class TestReviewSpecAndLessons(_State):
    def test_review_against_spec(self):
        from jarvis_v1.minimum import policy
        rc = {"verdict": "REQUEST_CHANGES", "issues": [{"line": 1}]}
        self.assertTrue(policy.review_against_spec(rc, True, True)["incompatible"])
        self.assertFalse(policy.review_against_spec(rc, True, False)["incompatible"])
        self.assertFalse(policy.review_against_spec({"verdict": "APPROVE"}, True, True)["incompatible"])

    def test_lessons(self):
        from jarvis_v1.minimum import knowledge, policy
        self.assertEqual(policy.lesson_from_violation("f", ["IMPORT:collections", "IMPORT_FROM:hashlib"], ["re"]),
                         "f: import non ammesso collections, hashlib; ammessi solo re.")
        knowledge.add_failure("LDC-X", "S1", "altra_funzione: qualcosa.")
        knowledge.add_failure("LDC-Y", "S2", "binding_equal: import non ammesso hashlib; ammessi solo json.")
        got = policy.lessons_for({"mission_id": "LDC-Y", "goal": "confronto binding", "tags": []}, {"function": "binding_equal"})
        self.assertEqual(got[0], "binding_equal: import non ammesso hashlib; ammessi solo json.")


class TestInferenceCache(_State):
    def test_identical_review_is_served_from_cache(self):
        from jarvis_v1.minimum import agents
        from orchestrator_v1.core import ollama_worker as ow
        calls = []
        orig = ow.call_local_model
        ow.call_local_model = lambda *a, **k: calls.append(1) or {"success": True, "response_text": '{"verdict":"APPROVE"}', "wall_seconds": 1}
        try:
            r1 = agents.infer("agent-b", "p", json_mode=True, cache=True)
            r2 = agents.infer("agent-b", "p", json_mode=True, cache=True)
            r3 = agents.infer("agent-b", "p2", json_mode=True, cache=True)
            r4 = agents.infer("agent-b", "p", json_mode=True, cache=False)
        finally:
            ow.call_local_model = orig
        self.assertEqual(len(calls), 3)
        self.assertTrue(r2.get("cached"))
        self.assertFalse(r1.get("cached") or r3.get("cached") or r4.get("cached"))
        self.assertEqual(r1["response_text"], r2["response_text"])


def host_tests(module, code, tests_code, timeout_s=40):
    """Test double for confine.run_tests: runs the (trusted, test-authored) code on the host in a temp dir."""
    d = tempfile.mkdtemp(prefix="ma3run_")
    try:
        Path(d, module + ".py").write_text(code, encoding="utf-8")
        Path(d, "acceptance_tests.py").write_text(tests_code, encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "unittest", "-q", "acceptance_tests"], cwd=d, capture_output=True, text=True, timeout=timeout_s)
        m = re.search(r"Ran (\d+) test", r.stderr)
        run = int(m.group(1)) if m else 0
        fails = re.search(r"failures=(\d+)", r.stderr)
        errs = re.search(r"errors=(\d+)", r.stderr)
        summ = {"tests_run": run, "failures": int(fails.group(1)) if fails else 0, "errors": int(errs.group(1)) if errs else 0,
                "details": [r.stderr[-600:]] if r.returncode else []}
        return {"executed": True, "passed": r.returncode == 0 and run > 0, "summary": summ, "exit_code": r.returncode, "timed_out": False,
                "violations": [], "stderr_tail": r.stderr[-800:]}
    finally:
        shutil.rmtree(d, ignore_errors=True)


class TestRunMicrotaskPolicy(_State):
    """run_microtask end to end with scripted agents: decomposition stages, agent switch, review cache, binding."""
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import agents, confine, knowledge, loop
        self.loop, self.agents, self.confine = loop, agents, confine
        self.orig = (agents.infer, confine.run_tests, confine.run_oracle, agents.compact_failures)
        self.calls = []
        self.script = {}
        knowledge.add_failure("MA-002", "X", "parse_register_delta in quarantena: ATTEMPTS_EXHAUSTED.")   # forces decomposition

        def fake_infer(agent_id, prompt, *, json_mode=False, model=None, timeout=300, num_predict=900, temperature=0.2, cache=False):
            model = model or agents.IDENTITIES[agent_id]["model"]
            self.calls.append((agent_id, model, json_mode))
            if json_mode:
                cid = re.search(r"code_id ([0-9a-f]{8})", prompt).group(1)
                return {"success": True, "response_text": json.dumps({"code_id": cid, "verdict": "APPROVE", "issues": []}),
                        "prompt_sha256": agents.prompt_sha(agent_id, prompt), "model": model}
            if agent_id == "agent-b" and self.script.get("patch"):
                return {"success": False, "error": "NO_PATCH_IN_SCRIPT", "prompt_sha256": "x"}
            code = self.script[model].pop(0) if isinstance(self.script.get(model), list) and self.script[model] else MA002_REF
            return {"success": True, "response_text": "```python\n" + code + "```", "prompt_sha256": agents.prompt_sha(agent_id, prompt), "model": model}
        agents.infer = fake_infer
        confine.run_tests = lambda module, code, tests, timeout_s=40: dict(host_tests(module, code, tests), code_sha256=__import__("hashlib").sha256(code.encode()).hexdigest())
        confine.run_oracle = lambda module, code, vec, timeout_s=40: {"executed": True, "passed": True, "cases": 1, "mismatches": 0, "vectors_sha256": "v"}
        agents.compact_failures = lambda details: "\n".join(details) or "AssertionError"

    def tearDown(self):
        self.agents.infer, self.confine.run_tests, self.confine.run_oracle, self.agents.compact_failures = self.orig
        super().tearDown()

    def run_mt(self):
        mission = self.loop.load_catalog()["MA-002"]
        cp = self.loop.Checkpoint("TASK_MA_002_T")
        return self.loop.run_microtask(cp, mission, mission["microtasks"][0]), cp

    def test_decomposed_mission_integrates_after_stages(self):
        final, cp = self.run_mt()
        self.assertEqual(final["outcome"], "INTEGRATE", final)
        st = cp.data["state"]
        n_stages = len(cp.get("05_select")["stages"])
        self.assertGreater(n_stages, 1)
        self.assertEqual(st["stage"], n_stages - 1)
        self.assertEqual(len([h for h in st["history"] if h.get("verified_stage")]), n_stages - 1)
        self.assertEqual([c for c in self.calls if c[2]], [("agent-b", "ministral-3:3b", True)])   # one review, by the non-author
        exp = self.loop.expected_receipt(cp, self.loop.load_catalog()["MA-002"], self.loop.load_catalog()["MA-002"]["microtasks"][0], final, "t" * 32, st["code"])
        self.assertEqual(exp["review_verdict"], "APPROVE")

    def test_agent_switch_after_stagnation(self):
        # rung 0 (qwen) keeps producing the same wrong code; agent-b's patch attempt yields nothing -> switch to rung 1 (gemma)
        self.script = {"qwen2.5:3b-instruct": [MA002_WRONG] * 10, "patch": True}
        from jarvis_v1.minimum import policy
        orig_dec = policy.decompose
        policy.decompose = lambda mt, size=2: [None]
        try:
            final, cp = self.run_mt()
        finally:
            policy.decompose = orig_dec
        self.assertEqual(final["outcome"], "INTEGRATE", final)
        impl_models = [c[1] for c in self.calls if c[0] == "agent-a" and not c[2]]
        self.assertEqual(impl_models[:2], ["qwen2.5:3b-instruct", "qwen2.5:3b-instruct"])
        self.assertIn("gemma3:4b", impl_models)
        outcomes = [json.loads(l) for l in open(Path(self.tmp) / "attempt_outcomes.jsonl")]
        self.assertTrue(any(o["model"] == "gemma3:4b" and o["verified"] for o in outcomes))

    def test_verified_reuse_is_zero_inference(self):
        from jarvis_v1.minimum import policy
        mission = self.loop.load_catalog()["MA-002"]
        mt = mission["microtasks"][0]
        policy.record_verified(self.loop._digests(mission, mt), MA002_REF, "MA-002", "INTEGRATE")
        final, cp = self.run_mt()
        self.assertEqual(final["outcome"], "INTEGRATE")
        self.assertEqual(final["author"], "jarvis")
        self.assertEqual([c for c in self.calls if not c[2]], [])        # no implementation inference at all
        self.assertEqual(cp.get("05_select")["deterministic_generator"], "verified_reuse")


if __name__ == "__main__":
    unittest.main()
