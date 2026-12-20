"""MINIMUM-AUTONOMY-02 P0 tests: mobile runtime isolation, attempt-bound receipts, independent oracle, admission gate,
claim fencing + concurrent integration uniqueness, sandbox crash recovery (AWC15 journal), STOP during inference."""
import ast
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
PKG = SERVER / "jarvis_v1" / "minimum"


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_ma2_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------ P0 mobile runtime isolation
class TestMobileIsolation(_State):
    OPERATIONAL = ("mobile_server.py", "pcstatus.py", "auth.py", "knowledge.py", "messages.py", "common.py", "loop.py",
                   "integrity.py", "receipts.py", "oracle.py", "confine.py", "agents.py")

    def test_no_static_import_of_generated(self):
        for name in self.OPERATIONAL:
            tree = ast.parse((PKG / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                    self.assertFalse(any("generated" in m for m in mods), (name, mods))
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "__import__":
                    self.fail("dynamic __import__ in %s" % name)
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "import_module":
                    self.fail("import_module in %s" % name)

    def test_runtime_never_loads_generated(self):
        before = {m for m in sys.modules if "jarvis_v1.minimum.generated" in m}
        from jarvis_v1.minimum import auth, mobile_server as ms
        auth._fails.clear()
        auth.set_password("isolation test pw")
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
            return r.status, json.loads(d or b"null") if r.getheader("Content-Type", "").startswith("application/json") else d, sc
        st, _, sc = req("POST", "/api/login", {"password": "isolation test pw"})
        self.assertEqual(st, 200)
        ck = sc.split(";")[0]
        for path in ("/api/status", "/api/missions", "/api/agents", "/api/registry", "/api/capabilities"):
            self.assertEqual(req("GET", path, cookie=ck)[0], 200, path)
        st, d, _ = req("GET", "/api/status", cookie=ck)
        self.assertIs(d["server"]["generated_code_loaded"], False)
        loaded = sorted({m for m in sys.modules if "jarvis_v1.minimum.generated" in m} - before)
        self.assertEqual(loaded, [], "generated code was imported into the server process")
        # session revocation still enforced
        self.assertEqual(req("POST", "/api/sessions/revoke_all", {}, cookie=ck)[0], 200)
        self.assertEqual(req("GET", "/api/status", cookie=ck)[0], 401)


# ------------------------------------------------------------------ P0 execution integrity: receipts
def _rc_kwargs(**over):
    h = lambda c: c * 64
    kw = dict(mission_id="MA-005", microtask_id="MA-005-T1", spec_sha256=h("1"), tests_sha256=h("2"), oracle_sha256=h("3"), attempt=2,
              author="agent-a", impl_msg_id="MSG-aaaaaaaaaaaa", code_sha256=h("4"), test_result_sha256=h("5"), oracle_result_sha256=h("6"),
              reviewer="agent-b", review_msg_id="MSG-bbbbbbbbbbbb", review_verdict="APPROVE", claim_token_sha256=h("7"))
    kw.update(over)
    return kw


class TestReceipts(_State):
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import receipts
        self.r = receipts
        self.rc = receipts.issue(**_rc_kwargs())
        self.exp = {k: v for k, v in _rc_kwargs().items()}

    def rej(self, rc, reason, exp=None):
        with self.assertRaises(self.r.ReceiptRejected) as cm:
            self.r.verify(rc, expected=exp if exp is not None else self.exp)
        self.assertEqual(cm.exception.reason, reason)

    def test_valid(self):
        self.assertTrue(self.r.verify(self.rc, expected=self.exp))

    def test_altered_field(self):
        self.rej(dict(self.rc, code_sha256="9" * 64), "MAC_MISMATCH")
        self.rej(dict(self.rc, reviewer="agent-c"), "MAC_MISMATCH")

    def test_stale_attempt_and_other_attempt(self):
        self.rej(self.rc, "MISMATCH:attempt", dict(self.exp, attempt=3))
        self.rej(self.rc, "MISMATCH:impl_msg_id", dict(self.exp, impl_msg_id="MSG-cccccccccccc"))
        self.rej(self.rc, "MISMATCH:code_sha256", dict(self.exp, code_sha256="8" * 64))
        self.rej(self.rc, "MISMATCH:claim_token_sha256", dict(self.exp, claim_token_sha256="0" * 64))
        self.rej(self.rc, "MISMATCH:spec_sha256", dict(self.exp, spec_sha256="a" * 64))

    def test_self_approval_and_not_approved(self):
        with self.assertRaises(self.r.ReceiptRejected):
            self.r.issue(**_rc_kwargs(reviewer="agent-a"))
        with self.assertRaises(self.r.ReceiptRejected):
            self.r.issue(**_rc_kwargs(review_verdict="REQUEST_CHANGES"))

    def test_shape_and_formats(self):
        self.rej(dict(self.rc, extra=1), "SHAPE")
        self.rej({k: v for k, v in self.rc.items() if k != "mac"}, "SHAPE")
        self.rej(dict(self.rc, mac="zz"), "MAC_FORMAT")
        self.rej(dict(self.rc, attempt=True), "ATTEMPT_FORMAT")
        self.rej(dict(self.rc, oracle_sha256="ABC"), "DIGEST_FORMAT:oracle_sha256")
        self.rej(self.rc, "EXPECTED_UNKNOWN_FIELD:nope", dict(self.exp, nope=1))
        self.rej("not a dict", "SHAPE")

    def test_other_key(self):
        Path(self.tmp, "receipt_key.bin").write_bytes(b"k" * 32)
        self.rej(self.rc, "MAC_MISMATCH")
        Path(self.tmp, "receipt_key.bin").write_bytes(b"short")
        self.rej(self.rc, "KEY_INVALID")


# ------------------------------------------------------------------ P0 independent oracle (comparison logic)
class TestOracleCompare(unittest.TestCase):
    def setUp(self):
        from jarvis_v1.minimum import oracle
        self.o = oracle
        self.v = {"module": "m", "function": "f", "cases": [{"args": [1], "expect": True}, {"args": [2], "expect": 1}, {"args": [3], "raises": "TypeError"},
                                                             {"args": [4], "expect": {"$float": "nan"}}, {"args": [5], "expect": {"a": [1, "x"]}}]}
        E = self.o._enc
        self.good = [{"ok": True, "r": E(True), "mutated": False}, {"ok": True, "r": E(1), "mutated": False}, {"ok": False, "exc": "TypeError"},
                     {"ok": True, "r": E(float("nan")), "mutated": False}, {"ok": True, "r": E({"a": [1, "x"]}), "mutated": False}]

    def test_pass(self):
        self.assertEqual(self.o.compare(self.v, self.good), (True, []))

    def test_type_strict(self):
        bad = list(self.good); bad[0] = {"ok": True, "r": self.o._enc(1), "mutated": False}
        self.assertFalse(self.o.compare(self.v, bad)[0])
        bad = list(self.good); bad[1] = {"ok": True, "r": self.o._enc(True), "mutated": False}
        self.assertFalse(self.o.compare(self.v, bad)[0])
        bad = list(self.good); bad[1] = {"ok": True, "r": self.o._enc(1.0), "mutated": False}
        self.assertFalse(self.o.compare(self.v, bad)[0])

    def test_exceptions_mutation_count_forgery(self):
        bad = list(self.good); bad[2] = {"ok": True, "r": self.o._enc(None), "mutated": False}
        self.assertEqual(self.o.compare(self.v, bad)[1][0]["why"], "EXPECTED_EXCEPTION")
        bad = list(self.good); bad[2] = {"ok": False, "exc": "ValueError"}
        self.assertFalse(self.o.compare(self.v, bad)[0])
        bad = list(self.good); bad[0] = {"ok": False, "exc": "KeyError"}
        self.assertEqual(self.o.compare(self.v, bad)[1][0]["why"], "UNEXPECTED_EXCEPTION")
        bad = list(self.good); bad[4] = dict(bad[4], mutated=True)
        self.assertEqual(self.o.compare(self.v, bad)[1][0]["why"], "INPUT_MUTATED")
        self.assertFalse(self.o.compare(self.v, self.good[:4])[0])
        self.assertFalse(self.o.compare(self.v, [{"ok": True, "r": "PASSED"}] * 5)[0])      # forged "all ok" without the expectations
        self.assertFalse(self.o.compare(self.v, None)[0])

    def test_dict_order_is_not_a_mismatch(self):
        v = {"cases": [{"args": [], "expect": {"a": 1, "b": 2}}]}
        self.assertTrue(self.o.compare(v, [{"ok": True, "r": self.o._enc({"b": 2, "a": 1}), "mutated": False}])[0])

    @unittest.skipUnless(os.name == "nt", "needs the AppContainer")
    def test_probe_no_false_mutation_and_detects_real_mutation(self):
        import tempfile as _t
        os.environ["NEXUS_MIN_STATE"] = _t.mkdtemp(prefix="nexus_ma2_orc_")
        try:
            from jarvis_v1.minimum import confine
            vec = self.o.load("LDC-001")
            ref = "def zone_temporal(zone, cutoff):\n    l, b, r = zone['left_at'], zone['born_at'], zone['right_at']\n    return bool(l <= b <= cutoff and (r is None or b < r <= cutoff) and zone['first_side'] != zone['completing_side'])\n"
            self.assertTrue(confine.run_oracle("zone_temporal", ref, vec)["passed"])
            mut = ref.replace("    l, b", "    zone['x'] = 1\n    l, b")
            res = confine.run_oracle("zone_temporal", mut, vec)
            self.assertFalse(res["passed"]); self.assertTrue(all(m["why"] == "INPUT_MUTATED" for m in res["mismatch_detail"]))
            vec5 = self.o.load("MA-005")
            ref5 = "def mission_progress(steps):\n    if not isinstance(steps, list):\n        raise TypeError\n    t = len(steps)\n    d = sum(1 for s in steps if isinstance(s, dict) and s.get('status') == 'DONE')\n    f = sum(1 for s in steps if isinstance(s, dict) and s.get('status') == 'FAILED')\n    return {'percent': int(round(100 * d / t)) if t else 0, 'failed': f, 'done': d, 'total': t}\n"
            self.assertTrue(confine.run_oracle("mission_progress", ref5, vec5)["passed"])
        finally:
            shutil.rmtree(os.environ.pop("NEXUS_MIN_STATE"), ignore_errors=True)

    def test_oracles_exist_and_hidden_from_tests(self):
        from jarvis_v1.minimum import loop
        cat = loop.load_catalog()
        self.assertGreaterEqual(len(cat), 13)
        for mid, m in cat.items():
            vec = self.o.load(mid)
            self.assertIsNotNone(vec, mid)
            inputs = self.o.inputs_only(vec)
            self.assertNotIn("expect", json.dumps(inputs))
            self.assertNotIn("raises", json.dumps(inputs))


# ------------------------------------------------------------------ P0 admission gate (LDC admission behaviour)
class TestAdmission(_State):
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import integrity, loop
        self.i, self.loop = integrity, loop
        self.m = loop.load_catalog()["MA-005"]
        man = loop.manifest_for(self.m)
        exp = (datetime.now(timezone.utc) + timedelta(seconds=600)).isoformat()
        self.rec = {"task_id": "TASK_MA_005", "action": "minimum_loop", "manifest": man,
                    "action_params": {"mission_id": "MA-005", "approved_by": "owner", "approved_digest": integrity.approval_digest(man, self.m)},
                    "dispatch_claim": {"token": "t" * 32, "lease_expires_at": exp}}

    def refused(self, rec, reason, token="t" * 32, mission="same", stop=False):
        with self.assertRaises(self.i.AdmissionRefused) as cm:
            self.i.admit(rec, token=token, mission=self.m if mission == "same" else mission, stop_requested=stop)
        self.assertEqual(cm.exception.reason, reason)

    def test_valid(self):
        self.assertTrue(self.i.admit(self.rec, token="t" * 32, mission=self.m, stop_requested=False))

    def test_refusals(self):
        self.refused(dict(self.rec, task_id="TASK_../x"), "TASK_ID_FORMAT")
        self.refused(dict(self.rec, action="shell"), "ACTION_NOT_ALLOWED")
        self.refused(self.rec, "CLAIM_TOKEN_EMPTY", token="")
        self.refused(self.rec, "CLAIM_TOKEN_MISMATCH", token="u" * 32)
        self.refused(dict(self.rec, dispatch_claim={"token": "", "lease_expires_at": self.rec["dispatch_claim"]["lease_expires_at"]}), "CLAIM_TOKEN_EMPTY", token="")
        past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.refused(dict(self.rec, dispatch_claim={"token": "t" * 32, "lease_expires_at": past}), "CLAIM_EXPIRED")
        self.refused(dict(self.rec, dispatch_claim={"token": "t" * 32}), "CLAIM_EXPIRY_UNREADABLE")
        self.refused(dict(self.rec, manifest=dict(self.rec["manifest"], premium_allowed=True)), "PREMIUM_NOT_FALSE")
        self.refused(dict(self.rec, action_params={"mission_id": "MA-005", "approved_digest": self.rec["action_params"]["approved_digest"]}), "NOT_APPROVED")
        self.refused(self.rec, "MISSION_UNKNOWN", mission=None)
        changed = json.loads(json.dumps(self.m)); changed["microtasks"][0]["acceptance_tests"] += "\n# weakened"
        self.refused(self.rec, "APPROVED_DIGEST_MISMATCH", mission=changed)
        self.refused(dict(self.rec, action_params=dict(self.rec["action_params"], approved_digest="x")), "APPROVED_DIGEST_MISSING")
        self.refused(self.rec, "STOP_PRESENT", stop=True)

    def test_premium_true_even_with_recomputed_digest(self):
        man = dict(self.rec["manifest"], premium_allowed=True)
        rec = dict(self.rec, manifest=man, action_params=dict(self.rec["action_params"], approved_digest=self.i.approval_digest(man, self.m)))
        self.refused(rec, "PREMIUM_NOT_FALSE")


# ------------------------------------------------------------------ P0 claims, takeover, fencing
class TestClaims(_State):
    def test_claim_takeover_and_fencing(self):
        from jarvis_v1.minimum import integrity, loop
        loop.seed()
        q = loop.queue()
        rec, tok = integrity.acquire(q)
        self.assertEqual((rec["task_id"], rec["state"]), ("TASK_MA_001", "RUNNING"))
        rec_b, tok_b = integrity.acquire(q)                                          # MA-001 held by a live owner -> next queued
        self.assertEqual(rec_b["task_id"], "TASK_MA_002")
        q.transition("TASK_MA_002", "BLOCKED", _claim_token=tok_b)
        integrity.renew(q, "TASK_MA_001", tok)
        with self.assertRaises(AssertionError):
            integrity.renew(q, "TASK_MA_001", "f" * 32)
        p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
        claim = dict(q.get("TASK_MA_001")["dispatch_claim"], owner_id="minimum-loop:%d" % p.pid)
        q.transition("TASK_MA_001", "RUNNING", dispatch_claim=claim)
        rec2, tok2 = integrity.acquire(q)                                           # holder dead -> takeover
        self.assertEqual(rec2["task_id"], "TASK_MA_001")
        self.assertNotEqual(tok2, tok)
        with self.assertRaises(AssertionError):
            q.assert_claim("TASK_MA_001", tok)                                     # old token fenced out
        q.assert_claim("TASK_MA_001", tok2)


class TestLeaseHeartbeat(_State):
    """Controlled clock (VEGETA 21:30: the 2 s sleep-based test failed once under load). No sleeps: time is injected into
    TaskQueue and integrity, so expiry/renewal boundaries are exact and load-independent."""
    def test_renew_extends_and_expiry_fences_with_controlled_clock(self):
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        from orchestrator_v1.core import task_queue as tq
        from jarvis_v1.minimum import integrity, loop
        clock = {"t": _dt(2026, 12, 21, 0, 0, 0, tzinfo=_tz.utc)}

        class FakeDT(_dt):
            @classmethod
            def now(cls, tz=None):
                return clock["t"]
        orig_tq, orig_in = tq.datetime, integrity.datetime
        tq.datetime, integrity.datetime = FakeDT, FakeDT
        try:
            loop.seed()
            q = loop.queue()
            rec, tok = integrity.acquire(q)
            lease = integrity.LEASE_S
            clock["t"] += _td(seconds=lease - 1); q.assert_claim(rec["task_id"], tok)          # 1 s before expiry: valid
            integrity.renew(q, rec["task_id"], tok)                                               # heartbeat -> new lease from now
            clock["t"] += _td(seconds=lease - 1); q.assert_claim(rec["task_id"], tok)          # valid only thanks to renewal
            clock["t"] += _td(seconds=1)                                                         # exactly at expiry
            with self.assertRaises(AssertionError):
                q.assert_claim(rec["task_id"], tok)
            with self.assertRaises(AssertionError):
                integrity.renew(q, rec["task_id"], tok)                                           # no renewal after expiry
            rec2, tok2 = integrity.acquire(q)                                                     # expired lease -> takeover
            self.assertEqual((rec2["task_id"], rec2["dispatch_claim"]["takeover_of"]), (rec["task_id"], tok))
        finally:
            tq.datetime, integrity.datetime = orig_tq, orig_in


class TestReviewBinding(_State):
    """MA-REVIEW-BIND-01: the receipt is refused unless the decision points at the exact implementation bytes."""
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import loop, messages, receipts, common
        self.loop, self.msg, self.r, self.c = loop, messages, receipts, common
        self.m = loop.load_catalog()["MA-005"]; self.mt = self.m["microtasks"][0]
        self.code = "def mission_progress(steps):\n    return {}\n"
        self.sha = common.sha256_text(self.code)
        self.impl = messages.post("MA-005", "agent-a", "jarvis", "IMPLEMENTATION", self.code)
        self.cp = loop.Checkpoint("TASK_MA_005")
        self.cp.data["state"] = {"code": self.code, "attempt": 1, "last_test": {"passed": True, "code_sha256": self.sha, "summary": {"tests_run": 3}},
                                 "last_oracle": {"passed": True, "code_sha256": self.sha, "cases": 8, "mismatches": 0, "vectors_sha256": "v"}}

    def review(self, **kw):
        body = {"code_id": kw.pop("cid", self.sha[:8]), "verdict": kw.pop("verdict", "APPROVE"), "issues": []}
        rm = self.msg.post("MA-005", kw.pop("frm", "agent-b"), "agent-a", kw.pop("kind", "REVIEW"), json.dumps(body),
                           in_reply_to=kw.pop("reply", [self.impl["msg_id"]]), meta={"reviewed_content_sha256": kw.pop("rsha", self.sha)})
        return {"impl_msg_id": self.impl["msg_id"], "review_msg_id": rm["msg_id"]}

    def rej(self, final, reason):
        with self.assertRaises(self.r.ReceiptRejected) as cm:
            self.loop.expected_receipt(self.cp, self.m, self.mt, final, "t" * 32, self.code)
        self.assertEqual(cm.exception.reason, reason)

    def test_bound_review_accepted(self):
        exp = self.loop.expected_receipt(self.cp, self.m, self.mt, self.review(), "t" * 32, self.code)
        self.assertEqual((exp["code_sha256"], exp["review_verdict"], exp["reviewer"]), (self.sha, "APPROVE", "agent-b"))

    def test_unbound_reviews_rejected(self):
        self.rej(self.review(reply=[]), "REVIEW_NOT_REPLY_TO_IMPLEMENTATION")
        self.rej(self.review(rsha="0" * 64), "REVIEW_NOT_ON_THESE_BYTES")
        self.rej(self.review(cid="deadbeef"), "REVIEW_CODE_ID_MISMATCH")
        self.rej(self.review(frm="agent-a"), "SELF_APPROVAL")
        self.rej(self.review(kind="DIAGNOSIS"), "REVIEW_KIND")
        self.cp.data["state"]["last_oracle"] = dict(self.cp.data["state"]["last_oracle"], code_sha256="1" * 64)
        self.rej(self.review(), "RESULTS_NOT_ON_THESE_BYTES")
        self.cp.data["state"]["last_oracle"] = dict(self.cp.data["state"]["last_oracle"], code_sha256=self.sha, passed=False)
        self.rej(self.review(), "RESULTS_NOT_ON_THESE_BYTES")


# ------------------------------------------------------------------ P0 concurrent integration uniqueness (real git, real AppContainer recheck)
WORKER = textwrap.dedent(r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from jarvis_v1.minimum import loop, messages, common
mid, tid = "MA-005", "TASK_MA_005"
mission = loop.load_catalog()[mid]; mt = mission["microtasks"][0]
cp = loop.Checkpoint(tid)
token = json.load(open(os.path.join(os.environ["NEXUS_MIN_STATE"], "token.json")))["token"]
final = json.load(open(os.path.join(os.environ["NEXUS_MIN_STATE"], "final.json")))
open(os.path.join(os.environ["NEXUS_MIN_STATE"], "go." + sys.argv[2]), "w").write("1")
while not all(os.path.exists(os.path.join(os.environ["NEXUS_MIN_STATE"], "go." + x)) for x in ("a", "b")):
    time.sleep(0.01)
cp.data["steps"].pop("12_integrate", None)
print(json.dumps(loop.integrate(cp, mission, mt, final, token)))
''')

REF_MA005 = '''def mission_progress(steps):
    if not isinstance(steps, list):
        raise TypeError
    t = len(steps)
    d = sum(1 for s in steps if isinstance(s, dict) and s.get("status") == "DONE")
    f = sum(1 for s in steps if isinstance(s, dict) and s.get("status") == "FAILED")
    return {"total": t, "done": d, "failed": f, "percent": int(round(100 * d / t)) if t else 0}
'''


@unittest.skipUnless(os.name == "nt", "AppContainer recheck needs Windows")
class TestConcurrentIntegration(_State):
    def test_two_processes_one_commit(self):
        repo = Path(self.tmp) / "repo"
        repo.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=NUL"] + list(a),
                                      capture_output=True, text=True)
        g("init", "-q"); (repo / "README").write_text("x"); g("add", "README"); g("commit", "-q", "-m", "init")
        os.environ["NEXUS_MIN_REPO"] = str(repo)
        try:
            import importlib
            from jarvis_v1.minimum import loop, messages, integrity, confine, oracle, receipts
            importlib.reload(loop)
            loop.seed()
            q = loop.queue()
            for r in q.list_by_state("QUEUED"):
                if r["task_id"] != "TASK_MA_005":
                    q.transition(r["task_id"], "CANCELLED")
            rec, tok = integrity.acquire(q)
            self.assertEqual(rec["task_id"], "TASK_MA_005")
            mt = loop.load_catalog()["MA-005"]["microtasks"][0]
            im = messages.post("MA-005", "agent-a", "jarvis", "IMPLEMENTATION", REF_MA005)
            rm = messages.post("MA-005", "agent-b", "agent-a", "REVIEW", json.dumps({"code_id": im["content_sha256"][:8], "verdict": "APPROVE", "issues": []}), in_reply_to=[im["msg_id"]],
                               meta={"reviewed_content_sha256": im["content_sha256"]})
            tr = confine.run_tests(mt["module"], REF_MA005, mt["acceptance_tests"])
            orc = confine.run_oracle(mt["module"], REF_MA005, oracle.load("MA-005"))
            self.assertTrue(tr["passed"]); self.assertTrue(orc["passed"], orc)
            cp = loop.Checkpoint("TASK_MA_005")
            cp.data["state"] = {"code": REF_MA005, "attempt": 1, "last_test": tr, "last_oracle": orc}
            cp.save()
            final = {"outcome": "INTEGRATE", "impl_msg_id": im["msg_id"], "review_msg_id": rm["msg_id"], "author": "agent-a", "reviewer": "agent-b"}
            loop._CTX.update(task_id=None, token=None)
            loop.issue_receipt(cp, loop.load_catalog()["MA-005"], mt, final, tok)
            json.dump({"token": tok}, open(Path(self.tmp, "token.json"), "w")); json.dump(final, open(Path(self.tmp, "final.json"), "w"))
            w = Path(self.tmp, "worker.py"); w.write_text(WORKER)
            procs = [subprocess.Popen([sys.executable, str(w), str(SERVER), x], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
                     for x in ("a", "b")]
            outs = [p.communicate(timeout=240) for p in procs]
            self.assertTrue(all(o[0].strip() for o in outs), [o[1][-1500:] for o in outs])
            results = [json.loads(o[0].strip().splitlines()[-1]) for o in outs]
            log = g("log", "--oneline", "--grep", "[MA-005-T1]", "--fixed-strings").stdout.strip().splitlines()
            self.assertEqual(len(log), 1, (results, outs))
            self.assertEqual(sorted(bool(r.get("idempotent_skip")) for r in results), [False, True], results)
            # a different receipt (new attempt) for an already integrated marker is refused, never silently skipped
            cp.data["state"]["attempt"] = 2
            cp.data["steps"].pop("11b_receipt", None); cp.data["steps"].pop("12_integrate", None); cp.save()
            loop.issue_receipt(cp, loop.load_catalog()["MA-005"], mt, final, tok)
            cp.data["steps"].pop("12_integrate", None)
            self.assertEqual(loop.integrate(cp, loop.load_catalog()["MA-005"], mt, final, tok).get("refused"), "MARKER_OTHER_RECEIPT")
            self.assertEqual(len(g("log", "--oneline", "--grep", "[MA-005-T1]", "--fixed-strings").stdout.strip().splitlines()), 1)
            # a stale (taken-over) claim cannot integrate
            q.transition("TASK_MA_005", "RUNNING", dispatch_claim=dict(q.get("TASK_MA_005")["dispatch_claim"], token="0" * 32))
            cp.data["steps"].pop("12_integrate", None)
            with self.assertRaises(AssertionError):
                loop.integrate(cp, loop.load_catalog()["MA-005"], mt, final, tok)
        finally:
            os.environ.pop("NEXUS_MIN_REPO", None)
            import importlib
            from jarvis_v1.minimum import loop
            importlib.reload(loop)


# ------------------------------------------------------------------ P0 sandbox crash recovery (reuse AWC15 recovery_journal)
@unittest.skipUnless(os.name == "nt", "AppContainer profile APIs are Windows-only")
class TestSandboxRecovery(_State):
    def test_leftover_of_dead_supervisor_is_cleaned(self):
        from jarvis_v1.minimum import confine
        p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
        base = Path(self.tmp, "sandbox", "a03-deadbeef0000"); (base / "ws").mkdir(parents=True); (base / "ws" / "x.py").write_text("1")
        eid = "c" * 32
        root = confine._journal_root()
        json.dump({"execution_id": eid, "state": "ACTIVE", "pid": p.pid, "installation": confine._installation_id(), "base": str(base),
                   "profile": "nexus.autoprog.test-nonexistent", "sid_text": "S-1-15-2-1-2-3-4-5-6-7"}, open(root / (eid + ".json"), "w"))
        alive = "d" * 32
        json.dump({"execution_id": alive, "state": "ACTIVE", "pid": os.getpid(), "installation": confine._installation_id(), "base": str(base) + "x",
                   "profile": "p", "sid_text": ""}, open(root / (alive + ".json"), "w"))
        res = confine.recover_leftovers()
        self.assertEqual([r["state"] for r in res], ["DONE"], res)
        self.assertFalse(base.exists())
        self.assertEqual(json.load(open(root / (alive + ".json")))["state"], "ACTIVE")       # live supervisor never recovered
        self.assertEqual(confine.recover_leftovers(), [])                                      # idempotent


# ------------------------------------------------------------------ P0 STOP during inference
class TestStopDuringInference(_State):
    def test_stop_interrupts_blocking_inference(self):
        from jarvis_v1.minimum import agents, common
        from orchestrator_v1.core import ollama_worker as ow
        orig_call, orig_rel = ow.call_local_model, ow.release_model
        ow.call_local_model = lambda *a, **k: (time.sleep(20), {"success": True, "response_text": "late"})[1]
        released = []
        ow.release_model = lambda m: released.append(m)
        try:
            threading.Timer(1.0, lambda: Path(self.tmp, "STOP").write_text("x")).start()
            t0 = time.time()
            with self.assertRaises(common.Stopped):
                agents.infer("agent-b", "prompt")
            self.assertLess(time.time() - t0, 5.0)
            self.assertEqual(released, ["ministral-3:3b"])
            usage = Path(self.tmp, "inference_usage.jsonl")
            self.assertFalse(usage.exists() and "late" in usage.read_text())                  # abandoned result never recorded as success
        finally:
            ow.call_local_model, ow.release_model = orig_call, orig_rel


class TestStripEmbeddedTests(unittest.TestCase):
    def test_strip(self):
        from jarvis_v1.minimum import agents, confine
        code = "import unittest\nimport re\n\ndef f(x):\n    return re.sub('a', 'b', x)\n\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(f('a'), 'b')\n\nif __name__ == '__main__':\n    unittest.main()\n"
        out = agents.strip_embedded_tests(code)
        self.assertNotIn("unittest", out); self.assertIn("def f(x)", out); self.assertIn("import re", out)
        self.assertEqual(confine.static_policy(out, ["re"]), [])
        plain = "def g():\n    return 1\n"
        self.assertEqual(agents.strip_embedded_tests(plain), plain)
        self.assertEqual(agents.strip_embedded_tests("def (:"), "def (:")
        tricky = "import os\nclass TestCase:\n    pass\nclass X(TestCase):\n    pass\n"
        self.assertIn("import os", agents.strip_embedded_tests(tricky))                  # non-unittest imports are never removed


if __name__ == "__main__":
    unittest.main()
