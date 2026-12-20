"""MINIMUM-AUTONOMY-01: deterministic tests (no model calls). Each test uses its own temporary state dir."""
import http.client
import json
import os
import shutil
import ssl
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_min_test_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestMessages(_State):
    def test_chain_and_tamper(self):
        from jarvis_v1.minimum import messages, common
        a = messages.post("M1", "agent-a", "jarvis", "IMPLEMENTATION", "def f(): pass\n")
        b = messages.post("M1", "agent-b", "agent-a", "REVIEW", '{"verdict":"APPROVE"}', in_reply_to=[a["msg_id"]])
        self.assertEqual(b["prev_hash"], a["hash"])
        self.assertTrue(messages.verify_chain()["ok"])
        p = messages.log_path()
        lines = p.read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[0]); rec["content"] = "def f(): return 1\n"
        lines[0] = json.dumps(rec, sort_keys=True)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        v = messages.verify_chain()
        self.assertFalse(v["ok"]); self.assertEqual(v["broken_at"], 1)


class TestStaticPolicy(unittest.TestCase):
    def test_policy(self):
        from jarvis_v1.minimum.confine import static_policy
        self.assertEqual(static_policy("import re\ndef f(x):\n    return re.sub('a','b',x)\n", ["re"]), [])
        bad = static_policy("import os\nfrom subprocess import run\ndef f():\n    open('x'); eval('1'); return ().__class__\n", ["re"])
        for v in ("IMPORT:os", "IMPORT_FROM:subprocess", "NAME:open", "NAME:eval", "DUNDER_ATTR:__class__"):
            self.assertIn(v, bad)
        self.assertTrue(static_policy("def (:", [])[0].startswith("SYNTAX_ERROR"))


class TestAuth(_State):
    def test_password_sessions_revoke_ratelimit(self):
        from jarvis_v1.minimum import auth
        self.assertFalse(auth.password_configured())
        with self.assertRaises(ValueError):
            auth.set_password("short")
        auth.set_password("correct horse battery")
        stored = Path(self.tmp, "mobile_auth.json").read_text()
        self.assertNotIn("correct horse", stored)
        self.assertTrue(auth.check_password("correct horse battery"))
        self.assertFalse(auth.check_password("wrong password!!"))
        t1 = auth.new_session("1.2.3.4", "ua"); t2 = auth.new_session("1.2.3.4", "ua")
        self.assertNotIn(t1, Path(self.tmp, "mobile_sessions.json").read_text())
        self.assertIsNotNone(auth.session_for(t1))
        auth.revoke(t1)
        self.assertIsNone(auth.session_for(t1)); self.assertIsNotNone(auth.session_for(t2))
        auth.revoke_all()
        self.assertIsNone(auth.session_for(t2))
        for _ in range(auth.MAX_FAILS):
            auth.record_fail("9.9.9.9")
        self.assertTrue(auth.rate_limited("9.9.9.9")); self.assertFalse(auth.rate_limited("8.8.8.8"))


class TestKnowledge(_State):
    def test_retrieve_and_register_guard(self):
        from jarvis_v1.minimum import knowledge
        knowledge.add_failure("MA-X", "sig", "fmt_duration: mostrare solo due unita", ["duration"])
        knowledge.add_knowledge("MA-Y", "SUCCESS", "human_bytes integrata", ["bytes"])
        r = knowledge.retrieve("durata fmt_duration", ["duration"])
        self.assertEqual(r[0]["kind"], "FAILURE")
        self.assertIsNone(knowledge.register_read("../secret.md"))
        self.assertIsNone(knowledge.register_read("MASTER_REGISTER_DELTA_..\\x.md"))


class TestQueueLifecycle(_State):
    def test_seed_goal_approval(self):
        from jarvis_v1.minimum import loop
        added = loop.seed()
        self.assertGreaterEqual(len(added), 5)
        self.assertEqual(loop.seed(), [])
        tid = loop.submit_goal("Aggiungi una vista del calendario")
        q = loop.queue()
        self.assertEqual(q.get(tid)["state"], "WAITING_APPROVAL")
        self.assertEqual(q.get(tid)["manifest"]["approval_required"], "EXPLICIT_USER_APPROVAL")
        from jarvis_v1.minimum import integrity
        claimed = []
        while True:                                              # a proposal is never claimable before approval
            rec, tok = integrity.acquire(q)
            if rec is None:
                break
            claimed.append(rec["task_id"])
            q.transition(rec["task_id"], "BLOCKED", _claim_token=tok)
        self.assertNotIn(tid, claimed)
        loop.decide(tid, True, who="test-owner")
        self.assertEqual(q.get(tid)["state"], "QUEUED")
        self.assertEqual(integrity.acquire(q)[0]["task_id"], tid)
        with self.assertRaises(ValueError):
            loop.decide(tid, True)

    def test_checkpoint_step_is_not_repeated(self):
        from jarvis_v1.minimum import loop, common
        cp = loop.Checkpoint("TASK_T1")
        calls = []
        loop.step(cp, "s1", lambda: calls.append(1) or "r1")
        cp2 = loop.Checkpoint("TASK_T1")                         # simulated restart: re-read from disk
        self.assertEqual(loop.step(cp2, "s1", lambda: calls.append(2) or "r2"), "r1")
        self.assertEqual(calls, [1])
        Path(self.tmp, "STOP").write_text("x")
        with self.assertRaises(common.Stopped):
            loop.step(cp2, "s2", lambda: "never")


class TestMobileHTTP(_State):
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import auth, mobile_server as ms
        self.ms = ms
        auth._fails.clear()
        auth.set_password("test password 123")
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]; s.close()
        self.th = threading.Thread(target=ms.serve, args=("127.0.0.1", self.port), daemon=True)
        self.th.start()
        for _ in range(50):
            if Path(self.tmp, "mobile_server.json").exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        self.ctx = ssl.create_default_context(cafile=str(Path(self.tmp, "tls", "cert.pem")))
        self.cookie = None

    def req(self, method, path, body=None, headers=None, csrf=True):
        c = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.ctx, timeout=60)
        h = dict(headers or {})
        if body is not None:
            h["Content-Type"] = "application/json"
            if csrf:
                h["X-Jarvis-Request"] = "1"
        if self.cookie:
            h["Cookie"] = self.cookie
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        sc = r.getheader("Set-Cookie")
        c.close()
        try:
            data = json.loads(data)
        except ValueError:
            pass
        return r.status, data, sc, r

    def test_flow(self):
        st, d, _, r = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", "/api/status")[0], 401)
        self.assertEqual(self.req("GET", "/api/missions")[0], 401)
        self.assertEqual(self.req("POST", "/api/login", {"password": "test password 123"}, csrf=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/login", {"password": "test password 123"}, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("POST", "/api/login", {"password": "nope nope nope"})[0], 401)
        st, d, sc, _ = self.req("POST", "/api/login", {"password": "test password 123"})
        self.assertEqual(st, 200)
        for attr in ("HttpOnly", "Secure", "SameSite=Strict"):
            self.assertIn(attr, sc)
        self.cookie = sc.split(";")[0]
        st, d, _, _ = self.req("GET", "/api/status")
        self.assertEqual(st, 200); self.assertIn("pc", d); self.assertIn("services", d)
        self.assertEqual(self.req("GET", "/api/capabilities")[0], 200)
        st, d, _, _ = self.req("POST", "/api/goals", {"text": "Prepara un riepilogo settimanale"})
        self.assertEqual(st, 200); tid = d["task_id"]
        st, d, _, _ = self.req("GET", "/api/missions")
        self.assertEqual([m for m in d["missions"] if m["task_id"] == tid][0]["state"], "WAITING_APPROVAL")
        self.assertEqual(self.req("POST", "/api/missions/%s/approve" % tid, {})[1]["state"], "QUEUED")
        self.assertEqual(self.req("POST", "/api/missions/%s/approve" % tid, {})[0], 409)
        for bad in ("/api/registry/..%2F..%2Fx.md", "/api/ollama/api/tags", "/v1/jarvis/chat", "/api/../server/app.py", "/.env"):
            self.assertIn(self.req("GET", bad)[0], (404,), bad)
        self.assertEqual(self.req("POST", "/api/stop", {})[0], 200)
        self.assertTrue(Path(self.tmp, "STOP").exists())
        self.assertEqual(self.req("POST", "/api/loop/start", {"max": 1})[1]["error"], "STOP_FLAG_PRESENT")
        self.req("POST", "/api/resume", {})
        self.assertFalse(Path(self.tmp, "STOP").exists())
        self.assertEqual(self.req("POST", "/api/sessions/revoke_all", {})[0], 200)
        self.assertEqual(self.req("GET", "/api/status")[0], 401)

    def test_bruteforce_lockout(self):
        for _ in range(5):
            self.req("POST", "/api/login", {"password": "wrong wrong wrong"})
        self.assertEqual(self.req("POST", "/api/login", {"password": "test password 123"})[0], 429)


if __name__ == "__main__":
    unittest.main()
