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
        for i in range(6):   # general memory that matches the goal words better than the function-specific lesson
            knowledge.add_knowledge("LDC-Z", "NOTE", "confronto binding dataset manifest hash nota %d" % i, ["binding"])
        knowledge.add_failure("LDC-Y", "S2", "binding_equal: import non ammesso hashlib; ammessi solo json.")
        got = policy.lessons_for({"mission_id": "LDC-Y", "goal": "confronto binding dataset manifest hash", "tags": ["binding"]}, {"function": "binding_equal"})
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
                cid = "deadbeef" if self.script.get("bad_cid") else re.search(r"code_id ([0-9a-f]{8})", prompt).group(1)
                verdict = self.script.get("review_verdict", "APPROVE")
                issues = [] if verdict == "APPROVE" else [{"line": 9, "problem": "il titolo va cercato anche nelle righe successive", "fix": "scorri tutte le righe"}]
                return {"success": True, "response_text": json.dumps({"code_id": cid, "verdict": verdict, "issues": issues}),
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

    def test_oracle_mismatch_after_patch_goes_back_to_implementer(self):
        # MA3-F17: agent-b must not patch its own patch after an oracle mismatch
        from jarvis_v1.minimum import policy
        self.script = {"qwen2.5:3b-instruct": [MA002_WRONG]}
        orig_infer, orig_oracle, orig_dec = self.agents.infer, self.confine.run_oracle, policy.decompose
        calls = self.calls
        def infer2(agent_id, prompt, **kw):
            if agent_id == "agent-b" and not kw.get("json_mode"):
                cid = re.search(r"code_id ([0-9a-f]{8})", prompt).group(1)
                calls.append(("agent-b", "ministral-3:3b", False))
                return {"success": True, "response_text": "code_id: %s\ncausa: tipo\n```python\n# patch\n%s```" % (cid, MA002_REF),
                        "prompt_sha256": "p", "model": "ministral-3:3b"}
            return orig_infer(agent_id, prompt, **kw)
        self.agents.infer = infer2
        self.confine.run_oracle = lambda module, code, vec, timeout_s=40: {"executed": True, "passed": "# patch" not in code, "cases": 1,
                                                                          "mismatches": 1 if "# patch" in code else 0, "vectors_sha256": "v"}
        policy.decompose = lambda mt, size=2: [None]
        try:
            final, cp = self.run_mt()
        finally:
            self.agents.infer, self.confine.run_oracle, policy.decompose = orig_infer, orig_oracle, orig_dec
        self.assertEqual(final["outcome"], "INTEGRATE", final)
        self.assertEqual([c[0] for c in calls if not c[2]][:3], ["agent-a", "agent-b", "agent-a"])

    def test_unbound_approve_never_integrates(self):
        # MA-REVIEW-BIND-01: an APPROVE that does not cite the exact code_id is not a decision on these bytes
        self.script = {"bad_cid": True}
        from jarvis_v1.minimum import policy
        orig_dec = policy.decompose
        policy.decompose = lambda mt, size=2: [None]
        try:
            final, cp = self.run_mt()
        finally:
            policy.decompose = orig_dec
        self.assertEqual((final["outcome"], final["reason"]), ("QUARANTINE", "REVIEW_UNBOUND"))
        self.assertTrue(all(h.get("unbound_approve") for h in cp.data["state"]["history"] if "review_msg_id" in h))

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


# ------------------------------------------------------------------ Jarvis Mobile (MA03 §5)
import http.client
import ssl
import threading
import time


class TestMobileMA03(_State):
    def test_redaction_of_operational_helper(self):
        from jarvis_v1.minimum import mobile_server as ms
        self.assertEqual(ms.redact("token=abc ok"), "token=[REDACTED] ok")
        self.assertEqual(ms.redact("Bearer x.y tskey-auth-1-A " + "f" * 40), "Bearer [REDACTED] [REDACTED] [REDACTED]")
        self.assertEqual(ms.redact("tokenizer"), "tokenizer")

    def test_exposure_refused_without_owner_authorization(self):
        from jarvis_v1.minimum import common, mobile_server as ms
        self.assertEqual(ms.exposure_allowed("127.0.0.1")[0], True)
        self.assertEqual(ms.exposure_allowed("0.0.0.0")[0], False)
        self.assertEqual(ms.exposure_allowed("100.101.102.103")[0], False)
        with self.assertRaises(SystemExit):
            ms.serve("0.0.0.0", 0)
        common.atomic_write_json(Path(self.tmp) / ms.EXPOSURE_FILE, {"authorized_by": "owner", "host": "100.101.102.103", "at": "x"})
        self.assertEqual(ms.exposure_allowed("100.101.102.103")[0], True)
        self.assertEqual(ms.exposure_allowed("0.0.0.0")[0], False)          # authorization is per exact host

    def test_notifications_step_up_and_policy_isolation(self):
        import ast
        from jarvis_v1.minimum import auth, loop, mobile_server as ms
        tree = ast.parse((SERVER / "jarvis_v1" / "minimum" / "policy.py").read_text(encoding="utf-8"))
        mods = [a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names] + \
               [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertFalse(any("generated" in m for m in mods))
        loop.seed()
        q = loop.queue()
        rec, tok = __import__("jarvis_v1.minimum.integrity", fromlist=["x"]).acquire(q)
        q.transition(rec["task_id"], "BLOCKED", _claim_token=tok, minimum_result={"outcome": "QUARANTINE", "reason": "token=SEGRETO1"})
        auth._fails.clear()
        auth.set_password("ma03 mobile pw")
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        threading.Thread(target=ms.serve, args=("127.0.0.1", port), daemon=True).start()
        for _ in range(60):
            if Path(self.tmp, "mobile_server.json").exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        ctx = ssl.create_default_context(cafile=str(Path(self.tmp, "tls", "cert.pem")))

        def req(m, p, b=None, cookie=None):
            c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=60)
            h = {"X-Jarvis-Request": "1", "Content-Type": "application/json"} if b is not None else {}
            if cookie:
                h["Cookie"] = cookie
            c.request(m, p, body=json.dumps(b) if b is not None else None, headers=h)
            r = c.getresponse(); d = r.read(); sc = r.getheader("Set-Cookie"); c.close()
            return r.status, json.loads(d or b"null"), sc
        self.assertEqual(req("GET", "/api/notifications")[0], 401)
        st, _, sc = req("POST", "/api/login", {"password": "ma03 mobile pw"})
        ck = sc.split(";")[0]
        st, d, _ = req("GET", "/api/notifications", cookie=ck)
        self.assertEqual(st, 200)
        n = [x for x in d["notifications"] if x["task_id"] == rec["task_id"]][0]
        self.assertIn("in quarantena", n["title"])
        self.assertIn("token=[REDACTED]", n["body"])
        self.assertNotIn("SEGRETO1", json.dumps(d))
        # step-up: an old session can STOP but cannot resume/start/approve
        sessions = auth._load_sessions()
        for v in sessions.values():
            v["created"] -= ms.STEP_UP_S + 5
        from jarvis_v1.minimum import common
        common.atomic_write_json(auth._sessions_path(), sessions)
        self.assertEqual(req("POST", "/api/stop", {}, cookie=ck)[0], 200)
        st, d, _ = req("POST", "/api/resume", {}, cookie=ck)
        self.assertEqual((st, d["error"]), (403, "REAUTH_REQUIRED"))
        self.assertEqual(req("POST", "/api/loop/start", {"max": 1}, cookie=ck)[0], 403)
        self.assertEqual(req("POST", "/api/missions/TASK_GOAL_X/approve", {}, cookie=ck)[0], 403)
        self.assertTrue(Path(self.tmp, "STOP").exists())
        # a fresh login restores the privilege
        st, _, sc2 = req("POST", "/api/login", {"password": "ma03 mobile pw"})
        self.assertEqual(req("POST", "/api/resume", {}, cookie=sc2.split(";")[0])[0], 200)
        self.assertFalse(Path(self.tmp, "STOP").exists())


# ------------------------------------------------------------------ Trading progressive admission (MA03 §6-7)
class TestTradingAdmission(_State):
    def setUp(self):
        super().setUp()
        import hashlib
        from jarvis_v1.minimum import common, integrity, loop
        self.h, self.c, self.i, self.loop = hashlib, common, integrity, loop
        q = {"all_passed": True, "checks": []}
        common.atomic_write_json(Path(self.tmp) / "tr_controls_qualification.json", q)
        self.qsha = hashlib.sha256((Path(self.tmp) / "tr_controls_qualification.json").read_bytes()).hexdigest()

    def spec_digest(self, m):
        return self.h.sha256(json.dumps(m["microtasks"][0], sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def admit_file(self, mids, **over):
        self.c.atomic_write_json(Path(self.tmp) / "tr_admission.json", {"admitted": {k: {"approved_by": "owner-directive:T", "spec_sha256": v} for k, v in mids.items()},
                                                                         "controls_qualification": {"sha256": over.get("qsha", self.qsha)}})

    def test_catalog_only_admitted_and_training(self):
        cat = self.loop.load_catalog()
        self.assertFalse(any(k.startswith("TR-") for k in cat))
        raw = json.load(open(self.loop.CATALOG_DIR / "tr" / "TR-003.json", encoding="utf-8"))
        self.admit_file({"TR-003": "x"})
        cat = self.loop.load_catalog()
        self.assertEqual([k for k in cat if k.startswith("TR-")], ["TR-003"])
        self.assertIs(cat["TR-003"]["integration_authorized"], False)
        m = cat["TR-003"]
        self.admit_file({"TR-003": self.spec_digest(m)})
        self.assertTrue(self.i.trading_admission(m))
        self.assertEqual(raw["admission"], "BLOCKED_PENDING_GATES")

    def rej(self, m, reason):
        with self.assertRaises(self.i.AdmissionRefused) as cm:
            self.i.trading_admission(m)
        self.assertEqual(cm.exception.reason, reason)

    def test_refusals(self):
        self.admit_file({"TR-003": "x"})
        m = self.loop.load_catalog()["TR-003"]
        d = self.spec_digest(m)
        self.rej(m, "TR_SPEC_CHANGED")
        self.c.atomic_write_json(Path(self.tmp) / "tr_admission.json", {"admitted": {}})
        self.rej(m, "TR_NOT_ADMITTED")
        self.c.atomic_write_json(Path(self.tmp) / "tr_admission.json", {"admitted": {"TR-003": {"approved_by": "jarvis", "spec_sha256": d}}})
        self.rej(m, "TR_NOT_ADMITTED")                              # only an owner directive admits
        self.admit_file({"TR-003": d}, qsha="0" * 64)
        self.rej(m, "TR_CONTROLS_NOT_QUALIFIED")
        self.admit_file({"TR-003": d})
        self.rej(dict(m, integration_authorized=True), "TR_INTEGRATION_NOT_ALLOWED")
        import copy
        m2 = copy.deepcopy(m); m2["microtasks"][0]["allowed_imports"] = ["os"]
        self.admit_file({"TR-003": self.spec_digest(m2)})
        self.rej(m2, "TR_UNSAFE_IMPORT")
        m3 = copy.deepcopy(m); m3["microtasks"][0]["objective"] += " dati del 2025-06-01"
        self.admit_file({"TR-003": self.spec_digest(m3)})
        self.rej(m3, "TR_SEALED_DATE")
        self.c.atomic_write_json(Path(self.tmp) / "tr_controls_qualification.json", {"all_passed": False})
        self.admit_file({"TR-003": d}, qsha=self.h.sha256((Path(self.tmp) / "tr_controls_qualification.json").read_bytes()).hexdigest())
        self.rej(m, "TR_CONTROLS_NOT_QUALIFIED")

    def test_admit_gate_routes_trading(self):
        self.admit_file({})
        self.loop.seed()                     # no TR seeded when none admitted
        self.assertFalse(any(r["task_id"].startswith("TASK_TR_") for r in self.loop.queue().list_all()))
        self.assertTrue(self.i.TASK_RE.fullmatch("TASK_TR_003"))

    def test_ldc_with_trading_tags_is_not_routed_to_trading_gate(self):
        # MA3-F18: the LDC training missions carry trading tags but are NOT Trading missions
        ldc = self.loop.load_catalog()["LDC-003"]
        self.c.atomic_write_json(Path(self.tmp) / "tr_admission.json", {"admitted": {}})
        self.loop.seed()
        q = self.loop.queue()
        rec = q.get("TASK_LDC_003")
        self.assertIn("trading", [t.lower() for t in ldc.get("tags", [])] + ["trading"])
        src = (SERVER / "jarvis_v1" / "minimum" / "integrity.py").read_text(encoding="utf-8")
        self.assertIn('if str(mission.get("mission_id", "")).startswith("TR-"):', src)
        self.assertNotIn('or "trading" in (mission.get("tags") or [])', src)


class TestRenderContract(_State):
    """MA3-F16: regexes reach the model exactly as written (no doubled backslashes)."""
    def test_regex_not_doubled(self):
        from jarvis_v1.minimum import agents, loop
        mt = loop.load_catalog()["MA-009"]["microtasks"][0]
        spec = {k: mt[k] for k in ("contract", "module", "function", "allowed_imports")}
        p = agents.implementer_prompt(spec, [], None, tests=None)
        self.assertIn(r"\b(password", p)
        self.assertNotIn(r"\\b(password", p)


class TestPrivateAccess(_State):
    """JARVIS MOBILE PRIVATE ACCESS 01: tailnet requests (via `tailscale serve`) only from owner-authorized devices."""
    def test_private_access_fail_closed_and_device_allowlist(self):
        from jarvis_v1.minimum import auth, common, mobile_server as ms
        auth._fails.clear()
        auth.set_password("private pw")
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        threading.Thread(target=ms.serve, args=("127.0.0.1", port), daemon=True).start()
        for _ in range(60):
            if Path(self.tmp, "mobile_server.json").exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        ctx = ssl.create_default_context(cafile=str(Path(self.tmp, "tls", "cert.pem")))
        ORIGIN = "https://desktop-x.tailnet.ts.net"

        def req(m, p, b=None, h=None):
            c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=60)
            hh = dict(h or {})
            if b is not None:
                hh.update({"X-Jarvis-Request": "1", "Content-Type": "application/json"})
            c.request(m, p, body=json.dumps(b) if b is not None else None, headers=hh)
            r = c.getresponse(); d = r.read(); c.close()
            return r.status, (json.loads(d or b"null") if r.getheader("Content-Type", "").startswith("application/json") else None)
        phone = {"X-Forwarded-For": "100.70.187.44", "Tailscale-User-Login": "owner@example"}
        self.assertEqual(req("GET", "/api/session")[0], 200)                       # local loopback, no proxy headers
        self.assertEqual(req("GET", "/api/session", h=phone), (403, {"error": "DEVICE_NOT_AUTHORIZED"}))   # no owner file: refused
        self.assertEqual(req("GET", "/", h=phone)[0], 403)                          # static pages too
        common.atomic_write_json(Path(self.tmp) / ms.PRIVATE_ACCESS_FILE, {"authorized_by": "owner", "allowed_tailnet_ips": ["100.70.187.44"],
                                                                          "allowed_logins": ["owner@example"], "allowed_origins": [ORIGIN]})
        self.assertEqual(req("GET", "/api/session", h=phone)[0], 200)
        self.assertEqual(req("GET", "/api/session", h={"X-Forwarded-For": "100.99.1.1", "Tailscale-User-Login": "owner@example"})[0], 403)
        self.assertEqual(req("GET", "/api/session", h={"X-Forwarded-For": "100.70.187.44", "Tailscale-User-Login": "intruder@example"})[0], 403)
        st, d = req("POST", "/api/login", {"password": "private pw"}, h=dict(phone, Origin=ORIGIN))
        self.assertEqual(st, 200)
        st, d = req("POST", "/api/login", {"password": "private pw"}, h=dict(phone, Origin="https://evil.example"))
        self.assertEqual((st, d["error"]), (403, "CSRF_REFUSED"))
        st, d = req("POST", "/api/login", {"password": "private pw"}, h={"Origin": ORIGIN})   # allowed origin only via tailnet proxy
        self.assertEqual((st, d["error"]), (403, "CSRF_REFUSED"))


class TestBestCandidate(_State):
    """ATC01 §2: best verified candidate preservation (department-neutral)."""
    def rec(self, code, **k):
        d = {"code": code, "attempt": 1, "author": "agent-a", "impl_msg_id": "MSG-a", "spec_sha256": "s" * 64, "tests_sha256": "t" * 64,
             "oracle_sha256": "o" * 64, "tests_passed": True, "oracle_passed": True, "oracle_mismatches": 0, "tests_failures": 0,
             "test_result_sha256": "r" * 64, "oracle_result_sha256": "q" * 64}
        d.update(k)
        return d

    def test_preserve_rules(self):
        from jarvis_v1.minimum import candidates as C
        self.assertEqual(C.preserve("trading", "TR-X", self.rec("a=1\n", oracle_passed=False)), (None, False))   # not verified
        r, ch = C.preserve("trading", "TR-X", self.rec("a=1\n"))
        self.assertTrue(ch and r["status"] == "PRESERVED_NOT_APPROVED")
        r2, ch2 = C.preserve("trading", "TR-X", self.rec("a=2\n", attempt=2))                      # equal rank: never overwrites
        self.assertFalse(ch2)
        self.assertEqual(C.best("trading", "TR-X")["code"], "a=1\n")
        self.assertTrue(C.is_regression("trading", "TR-X", {"tests_passed": True, "oracle_passed": False, "oracle_mismatches": 2}))
        self.assertFalse(C.is_regression("trading", "TR-X", self.rec("a=3\n")))
        self.assertIsNone(C.best("chart", "TR-X"))                                                   # namespaces are separate
        with self.assertRaises(ValueError):
            C.annotate("trading", "TR-X", code="evil")
        C.annotate("trading", "TR-X", arbitration={"verdict": "REQUEST_CHANGES"})
        self.assertEqual(C.best("trading", "TR-X")["arbitration"]["verdict"], "REQUEST_CHANGES")
        with self.assertRaises(ValueError):
            C.preserve("../x", "k", self.rec("a\n"))

    def test_tampered_record_is_ignored(self):
        from jarvis_v1.minimum import candidates as C, common
        C.preserve("minimum-loop", "MA-Z", self.rec("x=1\n"))
        p = Path(self.tmp) / "candidates" / "minimum-loop" / "MA-Z.json"
        d = json.loads(p.read_text(encoding="utf-8")); d["code"] = "x=2\n"; d["code_sha256"] = common.sha256_text("x=2\n")
        p.write_text(json.dumps(d), encoding="utf-8")
        self.assertIsNone(C.best("minimum-loop", "MA-Z"))

    def test_contradictions_link_rules(self):
        from jarvis_v1.minimum import candidates as C
        out = C.contradictions({"issues": [{"line": 3, "problem": "il titolo va cercato nelle righe successive"}]},
                               {"rules": ["title: guarda SOLO la prima riga non vuota del testo", "date: formato YYYY-MM-DD"]}, "test 5/5; oracolo ok")
        self.assertEqual(out[0]["related_rules"][0], "title: guarda SOLO la prima riga non vuota del testo")


class TestBestCandidateInLoop(TestRunMicrotaskPolicy):
    """Verified code rejected by spec-contradicting reviews is preserved; regressions restart from it; never integrated."""
    def test_preserved_restored_and_not_approved(self):
        from jarvis_v1.minimum import candidates as C, common, policy
        self.script = {"qwen2.5:3b-instruct": [MA002_REF, MA002_WRONG, MA002_WRONG, MA002_WRONG], "review_verdict": "REQUEST_CHANGES"}
        orig_dec = policy.decompose
        policy.decompose = lambda mt, size=2: [None]
        try:
            final, cp = self.run_mt()
        finally:
            policy.decompose = orig_dec
        self.assertEqual(final["outcome"], "QUARANTINE", final)
        ref_sha = common.sha256_text(self.agents.extract_code("```python\n" + MA002_REF + "```"))
        self.assertEqual(final["best_candidate"]["code_sha256"], ref_sha)
        self.assertEqual(final["best_candidate"]["status"], "PRESERVED_NOT_APPROVED")
        b = C.best("minimum-loop", "MA-002")
        self.assertTrue(b["contradictions"] and b["arbitration"]["verdict"] == "REQUEST_CHANGES")
        ev = [json.loads(l) for l in open(Path(self.tmp) / "loop_events.jsonl", encoding="utf-8")]
        kinds = [e["event"] for e in ev]
        for k in ("BEST_CANDIDATE_PRESERVED", "BEST_CANDIDATE_CONTRADICTED", "BEST_CANDIDATE_RESTORED", "BEST_CANDIDATE_KEPT_AT_QUARANTINE"):
            self.assertIn(k, kinds)
        self.assertNotIn("11b_receipt", cp.data["steps"])                                           # preservation is not approval


class TestIndependentQualificationGate(TestTradingAdmission):
    """ATC01 §7: TR-006A/B and TR-008 need an independent qualification of the essential controls, bound to the code."""
    def test_wave3_requires_independent_qualification(self):
        self.admit_file({"TR-008": "x"})
        m = self.loop.load_catalog()["TR-008"]
        self.assertTrue(m.get("requires_independent_qualification"))
        self.admit_file({"TR-008": self.spec_digest(m)})
        self.rej(m, "TR_INDEPENDENT_QUALIFICATION_MISSING")
        q = Path(self.tmp) / "independent_controls_qualification.json"
        good = {"qualifier": "VEGETA", "verdict": "ACCEPT_ISOLATED", "scope": ["essential_controls"], "controls_digest": self.i.essential_controls_digest()}
        for who in ("Claude", "producer", "jarvis", "agent-b"):
            self.c.atomic_write_json(q, dict(good, qualifier=who)); self.rej(m, "TR_INDEPENDENT_QUALIFICATION_MISSING")
        self.c.atomic_write_json(q, dict(good, verdict="CHANGES_REQUIRED")); self.rej(m, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        self.c.atomic_write_json(q, dict(good, scope=["mobile"])); self.rej(m, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        self.c.atomic_write_json(q, dict(good, controls_digest="0" * 64)); self.rej(m, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        self.c.atomic_write_json(q, good)
        self.rej(m, "TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
        # earlier waves (no flag) are unaffected
        self.admit_file({"TR-003": "x"}); m3 = self.loop.load_catalog()["TR-003"]
        self.admit_file({"TR-003": self.spec_digest(m3)})
        q.unlink()
        self.assertTrue(self.i.trading_admission(m3))
