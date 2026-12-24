"""DA01 tests (isolated state): owner-issued signed delegation, Jarvis operator identity, perimeter, expiry, revocation
(also during execution), STOP, restart recovery, no privilege escalation, no self-approval, dynamic team through the
ORIGINAL TeamExchange/EventLedger, delegated planner + Mission Factory inbox, continuous execution of authorized missions.
No real inference, no git commit (integrate is replaced), no market data, no premium."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

from test_minimum_autonomy_03 import MA002_REF, host_tests  # noqa: E402

ADD_REF = "def add_one(x):\n    if type(x) is not int:\n        raise TypeError('x')\n    return x + 1\n"
ADD_TESTS = ("import unittest\nfrom add1 import add_one as f\nclass T(unittest.TestCase):\n    def test_basic(self):\n        self.assertEqual(f(1), 2)\n"
             "    def test_type(self):\n        with self.assertRaises(TypeError):\n            f('1')\n    def test_big(self):\n        self.assertEqual(f(10**12), 10**12 + 1)\n")
SUB_REF = ADD_REF.replace("add_one", "sub_one").replace("x + 1", "x - 1")
SUB_TESTS = ADD_TESTS.replace("add1", "sub1").replace("add_one", "sub_one").replace("f(1), 2", "f(1), 0").replace("10**12 + 1", "10**12 - 1")


def factory_spec(mid, module, fn, ref, tests):
    delta = 1 if fn == "add_one" else -1
    oracle = [{"args": [0], "expect": delta}, {"args": [-5], "expect": -5 + delta}, {"args": [10 ** 12], "expect": 10 ** 12 + delta},
              {"args": [True], "raises": "TypeError"}, {"args": [1.5], "raises": "TypeError"}]
    return {"mission_id": mid, "title": "Funzione %s" % fn, "goal": "Utility affidabili per Jarvis Mobile: %s" % fn, "module": module,
            "function": fn, "signature": "%s(x: int) -> int" % fn, "rules": ["x non int -> TypeError"], "algorithm": ["controlla il tipo", "calcola"],
            "allowed_imports": [], "tests": tests, "reference": ref, "cases": [[0], [-5], [10 ** 12], [True], [1.5]],
            "oracle_cases": oracle, "oracle_source": "da01-independent-fixture", "tags": ["mobile", "utility"]}


class _State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_da01_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import auth, delegation, loop
        self.D, self.loop, self.auth = delegation, loop, auth
        self.orig_cat = loop.CATALOG_DIR
        self.cat = Path(self.tmp) / "missions"
        shutil.copytree(self.orig_cat, self.cat)
        loop.CATALOG_DIR = self.cat
        from jarvis_v1.minimum import oracle
        self.oracle, self.orig_orc = oracle, oracle.ORACLE_DIR
        oracle.ORACLE_DIR = self.cat / "oracles"                       # factory oracles live beside the (temporary) catalog
        self.token = auth.new_session("127.0.0.1", "da01-test")          # isolated owner session (temporary state only)

    def tearDown(self):
        self.loop.CATALOG_DIR = self.orig_cat
        self.oracle.ORACLE_DIR = self.orig_orc
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spec(self, **k):
        s = {"objectives": ["utility affidabili per Jarvis Mobile", "parsing del registro"], "departments": ["engineering"],
             "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "knowledge", "mission_factory", "team_exchange"],
             "repositories": ["NEXUS_FCC01"], "mission_patterns": ["MA-002", "MA-9*"],
             "file_globs": ["server/jarvis_v1/minimum/generated/register_delta.py", "server/jarvis_v1/minimum/generated/tests/*.py",
                            "server/jarvis_v1/minimum/generated/add1.py"],
             "resources": {"max_ram_gb": 6, "max_missions": 5, "max_inferences_per_mission": 20}, "duration_s": 3600, "premium_budget_eur": 0}
        s.update(k)
        return s

    def issue(self, **k):
        return self.D.issue(self.token, self.spec(**k))


class TestDelegatedAuthority(_State):
    def test_valid_delegation_and_operator_identity(self):
        rec = self.issue()
        self.assertTrue(self.D.ID_RE.fullmatch(rec["delegation_id"]))
        self.assertEqual(rec["operator"], "jarvis-operator:" + rec["delegation_id"])
        self.assertEqual(rec["premium_budget_eur"], 0)
        self.assertTrue(rec["issued_by"].startswith("owner@jarvis-mobile:session:"))
        self.assertEqual(self.D.load(rec["delegation_id"])["signature"], rec["signature"])
        for p in Path(self.tmp).rglob("*"):                                # the owner's token is never persisted
            if p.is_file() and p.name != "sessions.json":
                self.assertNotIn(self.token, p.read_text(encoding="utf-8", errors="ignore"))
        self.assertTrue(self.D.verify_activity(rec["delegation_id"]))

    def test_owner_presence_required(self):
        with self.assertRaises(self.D.DelegationError) as cm:
            self.D.issue("forged-token", self.spec())
        self.assertEqual(cm.exception.reason, "OWNER_SESSION_REQUIRED")
        with self.assertRaises(self.D.DelegationError) as cm:
            self.D.issue(None, self.spec())
        self.assertEqual(cm.exception.reason, "OWNER_SESSION_REQUIRED")
        from jarvis_v1.minimum import common
        p = Path(self.tmp) / "mobile_sessions.json"
        p = p if p.exists() else next(Path(self.tmp).glob("*session*.json"))
        data = common.read_json(p, {})
        for v in data.values():
            v["created"] -= 3600                                            # login older than the step-up window
        common.atomic_write_json(p, data)
        with self.assertRaises(self.D.DelegationError) as cm:
            self.issue()
        self.assertEqual(cm.exception.reason, "REAUTH_REQUIRED")

    def test_spec_limits_no_escalation(self):
        cases = [({"premium_budget_eur": 5}, "PREMIUM_BUDGET_MUST_BE_ZERO"), ({"tools": ["local_models", "broker"]}, "TOOLS_INVALID"),
                 ({"tools": ["premium_models"]}, "TOOLS_INVALID"), ({"tools": ["market_data"]}, "TOOLS_INVALID"),
                 ({"duration_s": 30 * 86400}, "DURATION_INVALID"), ({"file_globs": ["../MAX/**"]}, "FILE_GLOBS_INVALID"),
                 ({"departments": ["admin"]}, "DEPARTMENTS_INVALID"), ({"objectives": []}, "OBJECTIVES_INVALID"),
                 ({"resources": {"max_ram_gb": 64, "max_missions": 5, "max_inferences_per_mission": 20}}, "RESOURCES_INVALID")]
        for k, reason in cases:
            with self.assertRaises(self.D.DelegationError, msg=k) as cm:
                self.issue(**k)
            self.assertEqual(cm.exception.reason, reason, k)

    def test_altered_delegation_refused(self):
        rec = self.issue()
        from jarvis_v1.minimum import common
        p = Path(self.tmp) / "delegations" / (rec["delegation_id"] + ".json")
        for field, value in (("mission_patterns", ["*"]), ("expires_at", rec["expires_at"] + 86400), ("tools", rec["tools"] + ["broker"]),
                             ("premium_budget_eur", 10), ("operator", "owner")):
            bad = dict(rec, **{field: value})
            common.atomic_write_json(p, bad)
            with self.assertRaises(self.D.DelegationError, msg=field) as cm:
                self.D.load(rec["delegation_id"])
            self.assertEqual(cm.exception.reason, "DELEGATION_TAMPERED", field)
        other = self.issue()
        common.atomic_write_json(p, dict(other, delegation_id=rec["delegation_id"]))      # signature of another delegation
        with self.assertRaises(self.D.DelegationError):
            self.D.load(rec["delegation_id"])

    def test_expiry(self):
        rec = self.issue(duration_s=60)
        orig = self.D.time.time
        self.D.time.time = lambda: orig() + 61
        try:
            with self.assertRaises(self.D.DelegationError) as cm:
                self.D.load(rec["delegation_id"])
        finally:
            self.D.time.time = orig
        self.assertEqual(cm.exception.reason, "DELEGATION_EXPIRED")

    def test_revoke_modify_stop(self):
        rec = self.issue()
        new = self.D.modify(self.token, rec["delegation_id"], {"mission_patterns": ["MA-002"]})
        self.assertEqual(new["revision"], 2)
        self.assertEqual(new["supersedes"], rec["delegation_id"])
        with self.assertRaises(self.D.DelegationError) as cm:
            self.D.load(rec["delegation_id"])
        self.assertEqual(cm.exception.reason, "DELEGATION_REVOKED")
        self.D.revoke(self.token, new["delegation_id"])
        with self.assertRaises(self.D.DelegationError):
            self.D.load(new["delegation_id"])
        with self.assertRaises(self.D.DelegationError):                   # revocation needs the owner too
            self.D.revoke("forged", rec["delegation_id"])
        third = self.issue()
        (Path(self.tmp) / "STOP").write_text("x")
        with self.assertRaises(self.D.DelegationError) as cm:
            self.D.load(third["delegation_id"])
        self.assertEqual(cm.exception.reason, "STOP_PRESENT")

    def test_signed_but_forbidden_content_refused(self):
        # defence in depth: even a record re-signed by someone holding the key cannot carry premium or forbidden tools
        rec = self.issue()
        from jarvis_v1.minimum import common
        p = Path(self.tmp) / "delegations" / (rec["delegation_id"] + ".json")
        for field, value in (("tools", rec["tools"] + ["broker"]), ("premium_budget_eur", 1)):
            bad = dict(rec, **{field: value})
            bad["signature"] = self.D._sign(bad)
            common.atomic_write_json(p, bad)
            with self.assertRaises(self.D.DelegationError, msg=field) as cm:
                self.D.load(rec["delegation_id"])
            self.assertEqual(cm.exception.reason, "DELEGATION_TAMPERED")

    def test_perimeter(self):
        rec = self.issue()
        cat = self.loop.load_catalog()
        self.assertIsNone(self.D.perimeter_check(rec, cat["MA-002"]))
        self.assertEqual(self.D.perimeter_check(rec, cat["MA-007"]), "MISSION_NOT_IN_DELEGATION")
        wide = self.issue(mission_patterns=["MA-*", "TR-*"])
        self.assertTrue(self.D.perimeter_check(wide, cat["MA-007"]).startswith("FILE_NOT_DELEGATED"))
        self.assertEqual(self.D.perimeter_check(wide, json.loads((self.cat / "tr" / "TR-001.json").read_text(encoding="utf-8-sig"))), "DEPARTMENT_NOT_DELEGATED:trading")
        no_commit = self.issue(tools=["local_models", "appcontainer_tests", "hidden_oracle", "team_exchange"])
        self.assertEqual(self.D.perimeter_check(no_commit, cat["MA-002"]), "TOOL_NOT_DELEGATED:git_candidate_commit")

    def test_activity_chain_tamper_detected(self):
        rec = self.issue()
        self.D.activity(rec["delegation_id"], "MISSION_PLANNED", {"mission_id": "MA-002"})
        p = Path(self.tmp) / "delegations" / (rec["delegation_id"] + ".activity.jsonl")
        lines = p.read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0].replace("ISSUED", "REVOKED")
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(self.D.verify_activity(rec["delegation_id"]))

    def test_no_self_approval_api(self):
        for name in ("approve", "decide", "grant", "extend", "widen"):                    # the operator has no approval surface
            self.assertFalse(hasattr(self.D, name), name)


class TestDelegatedTeam(_State):
    def _claimed(self, mid="MA-002"):
        from jarvis_v1.minimum import integrity
        m = self.loop.load_catalog()[mid]
        q = self.loop.queue()
        man = self.loop.manifest_for(m)
        q.submit(man, action="minimum_loop", action_params={"mission_id": mid, "approved_by": "owner-directive:TEST",
                                                            "approved_digest": integrity.approval_digest(man, m)})
        q.transition(man["task_id"], "QUEUED")
        rec, token = integrity.acquire(q)
        return q, rec["task_id"], token

    def test_team_formed_and_direct_messages_in_original_ledger(self):
        from jarvis_v1 import service_delegation as sd
        from jarvis_v1.team_collaboration import TeamExchange
        from jarvis_v1.minimum.delegated_team import DelegatedTeam
        from orchestrator_v1.core.ledger import EventLedger
        orig = sd.issue
        sd.issue = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no owner-session delegation may be created"))
        try:
            rec = self.issue()
            q, tid, token = self._claimed()
            team = DelegatedTeam(rec["delegation_id"], q, tid, token)
            ledger = EventLedger(str(Path(self.tmp) / "team_ledger_v1.jsonl"))
            ex = TeamExchange(team, ledger, max_messages=32)
            ev = ex.send(team.grants["reviewer"].secret, "implementer", "MSG-1", {"kind": "DIAGNOSIS"})
            self.assertEqual(ev["payload"]["actor"], "agent-b@jarvis-operator:" + rec["delegation_id"])
            self.assertEqual(ev["payload"]["delegation_id"], rec["delegation_id"])
            self.assertEqual(len(ex.receive(team.grants["implementer"].secret)), 1)
            with self.assertRaises(PermissionError):
                ex.send("not-a-member", "reviewer", "MSG-2", {})
            with self.assertRaises(PermissionError):
                ex.receive("not-a-member")
            self.D.revoke(self.token, rec["delegation_id"])
            with self.assertRaises(self.D.DelegationError):
                ex.send(team.grants["reviewer"].secret, "implementer", "MSG-3", {})
        finally:
            sd.issue = orig

    def test_team_needs_claim_and_tool(self):
        from jarvis_v1.minimum.delegated_team import DelegatedTeam
        rec = self.issue()
        q, tid, token = self._claimed()
        team = DelegatedTeam(rec["delegation_id"], q, tid, token)
        team.claim_token = "stolen"
        with self.assertRaises(AssertionError):
            team.admit(team.grants["implementer"].secret)
        no_team = self.issue(tools=["local_models", "appcontainer_tests", "hidden_oracle"])
        with self.assertRaises(self.D.DelegationError):
            DelegatedTeam(no_team["delegation_id"], q, tid, token)


class _LoopFakes(_State):
    """Scripted agents and host tests; integration replaced by a recorded fake commit (no git in tests)."""
    def setUp(self):
        super().setUp()
        from jarvis_v1.minimum import agents, confine
        self.agents, self.confine = agents, confine
        self.orig = (agents.infer, confine.run_tests, confine.run_oracle, agents.compact_failures, self.loop.integrate)
        self.calls, self.hook = [], None
        self.agents.register_identities()

        def fake_infer(agent_id, prompt, *, json_mode=False, model=None, timeout=300, num_predict=900, temperature=0.2, cache=False):
            import re
            self.calls.append(agent_id)
            if self.hook:
                self.hook(len(self.calls))
            model = model or agents.IDENTITIES[agent_id]["model"]
            if json_mode:
                cid = re.search(r"code_id ([0-9a-f]{8})", prompt).group(1)
                return {"success": True, "response_text": json.dumps({"code_id": cid, "verdict": "APPROVE", "issues": []}),
                        "prompt_sha256": agents.prompt_sha(agent_id, prompt), "model": model}
            code = ADD_REF if "`add1.py`" in prompt else SUB_REF if "`sub1.py`" in prompt else MA002_REF     # by the module asked for (lessons may cite others)
            return {"success": True, "response_text": "```python\n" + code + "```", "prompt_sha256": agents.prompt_sha(agent_id, prompt), "model": model}
        agents.infer = fake_infer
        confine.run_tests = lambda module, code, tests, timeout_s=40: dict(host_tests(module, code, tests), code_sha256=__import__("hashlib").sha256(code.encode()).hexdigest())
        confine.run_oracle = lambda module, code, vec, timeout_s=40: {"executed": True, "passed": True, "cases": 1, "mismatches": 0, "vectors_sha256": "v"}
        agents.compact_failures = lambda details: "\n".join(details) or "AssertionError"

        def fake_integrate(cp, mission, mt, final, token):
            r = {"commit": "TESTCOMMIT-" + mission["mission_id"], "files": mt["files_allowed"]}
            cp.mark("12_integrate", r)
            return r
        self.loop.integrate = fake_integrate

    def tearDown(self):
        self.agents.infer, self.confine.run_tests, self.confine.run_oracle, self.agents.compact_failures, self.loop.integrate = self.orig
        super().tearDown()

    def inbox(self, *specs):
        d = self.cat / "factory_inbox"
        d.mkdir(exist_ok=True)
        oracle_dir = self.cat / "oracle_inbox"
        oracle_dir.mkdir(exist_ok=True)
        for s in specs:
            body = dict(s)
            cases = body.pop("oracle_cases", None)
            body.pop("oracle_source", None)
            (d / (s["mission_id"] + ".json")).write_text(json.dumps(body), encoding="utf-8")
            if cases:
                from jarvis_v1.minimum import mission_factory
                sealed = mission_factory.seal_oracle({
                    "mission_id": s["mission_id"], "oracle_id": s["mission_id"], "module": s["module"],
                    "function": s["function"], "tests_sha256": __import__("hashlib").sha256(s["tests"].encode()).hexdigest(),
                    "cases": cases}, session_token=self.token)
                (oracle_dir / (s["mission_id"] + ".json")).write_text(json.dumps(sealed), encoding="utf-8")

    def activity(self, did):
        return [r["kind"] for r in self.D.common.read_jsonl(Path(self.tmp) / "delegations" / (did + ".activity.jsonl"))]


class TestDelegatedLoop(_LoopFakes):
    def test_continuous_authorized_missions_with_team_and_waiting_out_of_perimeter(self):
        rec = self.issue()
        self.inbox(factory_spec("MA-901", "add1", "add_one", ADD_REF, ADD_TESTS), factory_spec("MA-902", "sub1", "sub_one", SUB_REF, SUB_TESTS))
        res = self.loop.run(5, delegation_id=rec["delegation_id"])
        done = {r["task_id"]: r["outcome"] for r in res}
        self.assertEqual(done.get("TASK_MA_901"), "INTEGRATE", res)
        self.assertEqual(done.get("TASK_MA_002"), "INTEGRATE", res)
        q = self.loop.queue()
        self.assertEqual(q.get("TASK_MA_902")["state"], "WAITING_APPROVAL")                 # sub1.py outside the delegated files
        self.assertIn("fuori delega", q.get("TASK_MA_902")["manifest"]["created_by"])
        for tid in ("TASK_MA_901", "TASK_MA_002"):
            r = q.get(tid)
            self.assertEqual(r["action_params"]["approved_by"], rec["operator"])
            self.assertEqual(r["state"], "COMPLETED")
        kinds = self.activity(rec["delegation_id"])
        for k in ("ISSUED", "FACTORY_BUILT", "MISSION_PLANNED", "MISSION_STARTED", "TEAM_FORMED", "TEAM_CLOSED", "MISSION_DONE", "OUT_OF_PERIMETER"):
            self.assertIn(k, kinds)
        self.assertEqual(kinds.count("MISSION_DONE"), 2)
        led = [json.loads(l) for l in open(Path(self.tmp) / "team_ledger_v1.jsonl", encoding="utf-8")]
        team_msgs = [e for e in led if e.get("event_type") == "TEAM_MESSAGE"]
        self.assertTrue(team_msgs)
        self.assertTrue(all(e["payload"]["actor"].endswith("@" + rec["operator"]) for e in team_msgs))
        senders = {e["payload"]["sender"] for e in team_msgs}
        self.assertTrue({"coordinator", "reviewer"} <= senders | {"implementer"}, senders)
        self.assertTrue(self.D.verify_activity(rec["delegation_id"]))
        self.assertFalse((Path(self.tmp) / "independent_controls_qualification.json").exists())

    def test_revocation_during_execution_halts(self):
        rec = self.issue()
        self.hook = lambda n: self.D.revoke(self.token, rec["delegation_id"]) if n == 1 else None
        res = self.loop.run(3, delegation_id=rec["delegation_id"])
        self.assertEqual(res[0]["outcome"], "DELEGATION_HALTED", res)
        self.assertEqual(res[0]["reason"], "DELEGATION_REVOKED")
        r = self.loop.queue().get(res[0]["task_id"])
        self.assertEqual(r["state"], "BLOCKED")
        self.assertEqual(r["minimum_result"]["outcome"], "AWAITING_AUTHORIZATION")
        self.assertFalse(list(Path(self.tmp).rglob("receipt*.json")) and any("11b_receipt" in p.read_text() for p in Path(self.tmp).rglob("checkpoint.json")))
        self.assertEqual(len(res), 1)                                                     # nothing else runs on a revoked delegation
        self.assertIn("MISSION_HALTED", self.activity(rec["delegation_id"]))

    def test_revocation_halts_without_team_by_step_guard(self):
        # no team_exchange tool: no team is formed, the per-step delegation guard alone must stop the mission
        rec = self.issue(tools=["local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "knowledge"])
        self.hook = lambda n: self.D.revoke(self.token, rec["delegation_id"]) if n == 1 else None
        res = self.loop.run(2, delegation_id=rec["delegation_id"])
        self.assertEqual((res[0]["outcome"], res[0]["reason"]), ("DELEGATION_HALTED", "DELEGATION_REVOKED"), res)
        self.assertNotIn("TEAM_FORMED", self.activity(rec["delegation_id"]))

    def test_expiry_before_next_mission_stops_planning(self):
        rec = self.issue(duration_s=60)
        orig = self.D.time.time
        self.D.time.time = lambda: orig() + 120
        try:
            res = self.loop.run(3, delegation_id=rec["delegation_id"])
        finally:
            self.D.time.time = orig
        self.assertEqual(res, [])
        ev = [json.loads(l) for l in open(Path(self.tmp) / "loop_events.jsonl", encoding="utf-8")]
        self.assertTrue(any(e["event"] == "DELEGATION_CANNOT_ACT" and e["reason"] == "DELEGATION_EXPIRED" for e in ev))

    def test_stop_honoured_in_delegated_run(self):
        rec = self.issue()
        self.hook = lambda n: (Path(self.tmp) / "STOP").write_text("x") if n == 1 else None
        res = self.loop.run(3, delegation_id=rec["delegation_id"])
        self.assertEqual(res[-1]["outcome"], "STOPPED", res)
        self.assertNotEqual(self.loop.queue().get(res[-1]["task_id"])["state"], "COMPLETED")

    def test_forged_operator_approval_refused(self):
        from jarvis_v1.minimum import integrity
        rec = self.issue()
        cat = self.loop.load_catalog()
        q = self.loop.queue()
        cases = [("MA-002", {"approved_by": rec["operator"]}, "DELEGATION_ID_INVALID"),                 # operator approval without delegation
                 ("MA-007", {"approved_by": rec["operator"], "delegation_id": rec["delegation_id"]}, "MISSION_NOT_IN_DELEGATION"),
                 ("MA-901", {"approved_by": "jarvis-operator:DLG-000000000000", "delegation_id": rec["delegation_id"]}, "APPROVER_NOT_THE_DELEGATED_OPERATOR")]
        self.inbox(factory_spec("MA-901", "add1", "add_one", ADD_REF, ADD_TESTS))
        from jarvis_v1.minimum import mission_factory as F
        m, o, _ = F.build(json.loads((self.cat / "factory_inbox" / "MA-901.json").read_text()))
        F.write(m, o)
        cat = self.loop.load_catalog()
        for mid, params, reason in cases:
            man = self.loop.manifest_for(cat[mid])
            q.submit(man, action="minimum_loop", action_params=dict(params, mission_id=mid, approved_digest=integrity.approval_digest(man, cat[mid])))
            q.transition(man["task_id"], "QUEUED")
            r = self.loop.run_mission()
            self.assertEqual((r["outcome"], r["reason"]), ("AWAITING_AUTHORIZATION", reason), mid)
            self.assertEqual(q.get(man["task_id"])["state"], "BLOCKED")
        self.assertEqual(self.calls, [])                                                   # nothing executed

    def test_restart_recovery_rechecks_delegation(self):
        rec = self.issue()

        class Crash(BaseException):
            pass

        def crash(n):
            if n == 1:
                raise Crash()
        self.hook = crash
        with self.assertRaises(Crash):
            self.loop.run(1, delegation_id=rec["delegation_id"])
        q = self.loop.queue()
        tid = "TASK_MA_002"
        self.assertEqual(q.get(tid)["state"], "RUNNING")
        data = json.loads(Path(self.tmp, "task_queue.json").read_text(encoding="utf-8"))
        data[tid]["dispatch_claim"]["lease_expires_at"] = "2000-01-01T00:00:00+00:00"        # the crashed holder's lease ran out
        Path(self.tmp, "task_queue.json").write_text(json.dumps(data), encoding="utf-8")
        self.hook = None
        res = self.loop.run(1, delegation_id=rec["delegation_id"])
        self.assertEqual(res[0]["task_id"], tid)
        self.assertEqual(res[0]["outcome"], "INTEGRATE", res)
        self.assertEqual(self.activity(rec["delegation_id"]).count("MISSION_STARTED"), 2)       # delegation re-verified on resume

    def test_resume_after_revocation_refused(self):
        rec = self.issue()

        class Crash(BaseException):
            pass
        self.hook = lambda n: (_ for _ in ()).throw(Crash()) if n == 1 else None
        with self.assertRaises(Crash):
            self.loop.run(1, delegation_id=rec["delegation_id"])
        self.D.revoke(self.token, rec["delegation_id"])
        data = json.loads(Path(self.tmp, "task_queue.json").read_text(encoding="utf-8"))
        data["TASK_MA_002"]["dispatch_claim"]["lease_expires_at"] = "2000-01-01T00:00:00+00:00"
        Path(self.tmp, "task_queue.json").write_text(json.dumps(data), encoding="utf-8")
        self.hook = None
        r = self.loop.run_mission()
        self.assertEqual((r["outcome"], r["reason"]), ("AWAITING_AUTHORIZATION", "DELEGATION_REVOKED"))

    def test_mission_budget_exhausted(self):
        rec = self.issue(resources={"max_ram_gb": 6, "max_missions": 1, "max_inferences_per_mission": 20})
        self.inbox(factory_spec("MA-901", "add1", "add_one", ADD_REF, ADD_TESTS))
        res = self.loop.run(5, delegation_id=rec["delegation_id"])
        self.assertEqual(len(res), 1, res)
        ev = [json.loads(l) for l in open(Path(self.tmp) / "loop_events.jsonl", encoding="utf-8")]
        self.assertTrue(any(e["event"] == "DELEGATION_CANNOT_ACT" and e["reason"] == "MISSION_BUDGET_EXHAUSTED" for e in ev))

    def test_trading_waits_for_independent_qualification(self):
        from jarvis_v1.minimum import common
        common.atomic_write_json(Path(self.tmp) / "tr_admission.json", {"admitted": {m: {"approved_by": "owner-directive:TEST"} for m in ("TR-006A", "TR-006B", "TR-008")}})
        rec = self.issue(departments=["engineering", "trading"], mission_patterns=["TR-006*", "TR-008"], file_globs=["state/**"])
        self.loop.run(2, delegation_id=rec["delegation_id"])
        kinds = self.activity(rec["delegation_id"])
        self.assertIn("AWAITING_INDEPENDENT_QUALIFICATION", kinds)
        self.assertNotIn("MISSION_PLANNED", kinds)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
