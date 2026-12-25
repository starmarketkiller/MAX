"""PR10 concurrent authority closure. Fixture identity is not real VEGETA or OWNER admission."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _PR10(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr10_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        os.environ["NEXUS_SERVICE_DELEGATIONS"] = str(Path(self.tmp) / "delegations.json")
        from jarvis_v1.minimum import review_bridge, common, loop, integrity
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta
        self.bridge, self.common, self.loop, self.integrity = review_bridge, common, loop, integrity
        self.pa, self.sd = pa, sd
        self.owner = owner_session(pa, "pr10-owner")
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        os.environ.pop("NEXUS_MIN_PAUSE_BEFORE_COMMIT", None)
        os.environ.pop("NEXUS_OAC011_ADMISSION_TTL_S", None)
        os.environ.pop("NEXUS_SERVICE_DELEGATIONS", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_nonfinite_and_overlong_ttl_are_refused(self):
        for raw in ("inf", "nan", "0", "-1", "3601"):
            os.environ["NEXUS_OAC011_ADMISSION_TTL_S"] = raw
            with self.assertRaises(self.bridge.ReviewRefused) as ctx:
                self.bridge.admit_owner_readonly(self.owner)
            self.assertEqual(ctx.exception.reason, "OWNER_ADMISSION_TTL_INVALID")

    def test_obsolete_fence_cannot_complete_after_recovery(self):
        state = tempfile.mkdtemp(prefix="nexus_pr10_fence_")
        env = os.environ.copy()
        env["NEXUS_MIN_STATE"] = state
        env["NEXUS_SERVICE_DELEGATIONS"] = str(Path(state) / "delegations.json")
        env["PYTHONPATH"] = str(SERVER) + os.pathsep + str(SERVER / "tests")
        env["OAC_REAL_INFERENCE"] = "0"
        env["NEXUS_MIN_REPO"] = str(self.loop.REPO_ROOT)
        child = SERVER / "tests" / "oac_pr09_resume_child.py"
        proc = subprocess.run([sys.executable, "-B", str(child)], capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(proc.returncode, 91, proc.stderr)
        resume = subprocess.run(
            [sys.executable, "-B", "-c",
             "from jarvis_v1.minimum import loop, review_bridge; import json; "
             "before=loop.queue().get('TASK_OAC_011')['dispatch_claim']; "
             "out=loop.run_mission(); "
             "after=loop.queue().get('TASK_OAC_011'); "
             "stale=review_bridge.complete_readonly(None, before.get('executor_fence') or before.get('token')); "
             "print(json.dumps({'before': before, 'out': out, 'after': after.get('dispatch_claim'), "
             "'state': after.get('state'), 'stale': stale}))"],
            capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(resume.returncode, 0, resume.stderr)
        payload = json.loads(resume.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["out"]["outcome"], "COMPLETED_READ_ONLY")
        self.assertEqual(payload["state"], "COMPLETED")
        self.assertNotEqual(payload["after"]["executor_fence"], payload["before"].get("executor_fence") or payload["before"]["token"])
        self.assertEqual(payload["after"]["token"], payload["before"]["token"])
        self.assertGreater(int(payload["after"]["generation"]), int(payload["before"].get("generation") or 0))
        self.assertFalse(payload["stale"].get("accepted"))
        lineage = (Path(state) / "recovery_lineage.jsonl").read_text(encoding="utf-8")
        self.assertEqual(lineage.count("READONLY_CLAIM_RESUME"), 1)
        shutil.rmtree(state, ignore_errors=True)

    def test_two_real_processes_yield_one_holder_effect_and_lineage(self):
        state = tempfile.mkdtemp(prefix="nexus_pr10_race_")
        env = os.environ.copy()
        env["NEXUS_MIN_STATE"] = state
        env["NEXUS_SERVICE_DELEGATIONS"] = str(Path(state) / "delegations.json")
        env["PYTHONPATH"] = str(SERVER) + os.pathsep + str(SERVER / "tests")
        env["OAC_REAL_INFERENCE"] = "0"
        env["NEXUS_MIN_REPO"] = str(self.loop.REPO_ROOT)
        child = SERVER / "tests" / "oac_pr09_resume_child.py"
        proc = subprocess.run([sys.executable, "-B", str(child)], capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(proc.returncode, 91, proc.stderr)
        racers = []
        for i in range(2):
            ready = Path(state) / ("ready_%d" % i)
            child_env = env.copy()
            child_env["OAC_PR10_READY"] = str(ready)
            child_env["OAC_PR10_GO"] = str(Path(state) / "go")
            racers.append(subprocess.Popen(
                [sys.executable, "-B", str(SERVER / "tests" / "oac_pr10_race_child.py")],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=child_env, cwd=str(SERVER)))
        deadline = time.time() + 20
        while time.time() < deadline and not all((Path(state) / ("ready_%d" % i)).exists() for i in range(2)):
            time.sleep(0.02)
        (Path(state) / "go").write_text("1", encoding="utf-8")
        results = []
        for racer in racers:
            out, err = racer.communicate(timeout=40)
            self.assertEqual(racer.returncode, 0, err)
            results.append(json.loads(out.strip().splitlines()[-1]))
        completed = [row for row in results if row.get("outcome") == "COMPLETED_READ_ONLY"]
        self.assertEqual(len(completed), 1, results)
        final = subprocess.run(
            [sys.executable, "-B", "-c",
             "from jarvis_v1.minimum import loop; import json; t=loop.queue().get('TASK_OAC_011'); "
             "print(json.dumps({'state': t.get('state'), 'claim': t.get('dispatch_claim')}))"],
            capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(final.returncode, 0, final.stderr)
        queue = json.loads(final.stdout.strip().splitlines()[-1])
        self.assertEqual(queue["state"], "COMPLETED")
        completions = list((Path(state) / "readonly_completions" / "OAC-011").glob("1.json"))
        self.assertEqual(len(completions), 1)
        lineage = (Path(state) / "recovery_lineage.jsonl").read_text(encoding="utf-8")
        self.assertEqual(lineage.count("READONLY_CLAIM_RESUME"), 1)
        owners = {row.get("owner_id") for row in results if row.get("outcome") == "COMPLETED_READ_ONLY"}
        self.assertEqual(len(owners), 1)
        shutil.rmtree(state, ignore_errors=True)

    def test_revocation_before_commit_prevents_effect(self):
        state = tempfile.mkdtemp(prefix="nexus_pr10_revoke_")
        env = os.environ.copy()
        env["NEXUS_MIN_STATE"] = state
        env["NEXUS_SERVICE_DELEGATIONS"] = str(Path(state) / "delegations.json")
        env["PYTHONPATH"] = str(SERVER) + os.pathsep + str(SERVER / "tests")
        env["OAC_REAL_INFERENCE"] = "0"
        env["NEXUS_MIN_REPO"] = str(self.loop.REPO_ROOT)
        env["OAC_PR10_DELEGATION"] = str(Path(state) / "delegation_id.txt")
        proc = subprocess.Popen(
            [sys.executable, "-B", str(SERVER / "tests" / "oac_pr10_commit_child.py")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(SERVER))
        ready = Path(state) / "pause_before_commit.ready"
        deadline = time.time() + 30
        while time.time() < deadline and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists(), proc.stderr.read() if proc.stderr else "no ready")
        delegation_id = (Path(state) / "delegation_id.txt").read_text(encoding="utf-8").strip()
        revoke = subprocess.run(
            [sys.executable, "-B", "-c",
             "from jarvis_v1 import service_delegation as sd, principal_admission as pa; "
             "from oac_pr07_fixture import owner_session; from pathlib import Path; import os; "
             "store=sd.DelegationStore(Path(os.environ['NEXUS_MIN_STATE'])/'delegations.json'); "
             "print(sd.revoke(store, owner_session(pa, 'pr10-revoke-owner'), %r))" % delegation_id],
            capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(revoke.returncode, 0, revoke.stderr)
        self.assertIn("True", revoke.stdout)
        (Path(state) / "pause_before_commit.go").write_text("1", encoding="utf-8")
        out, err = proc.communicate(timeout=40)
        self.assertEqual(proc.returncode, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertNotEqual((payload.get("completion") or {}).get("outcome"), "COMPLETED_READ_ONLY")
        self.assertNotEqual(payload.get("state"), "COMPLETED")
        self.assertFalse((Path(state) / "readonly_completions" / "OAC-011" / "1.json").exists())
        shutil.rmtree(state, ignore_errors=True)

    def test_stop_before_commit_prevents_effect(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_PAUSE_BEFORE_COMMIT"] = "1"
        import threading
        result = {}

        def run():
            result["consumed"] = self.bridge.consume_review(principal, "OAC-011", 1)

        worker = threading.Thread(target=run)
        worker.start()
        ready = Path(self.tmp) / "pause_before_commit.ready"
        deadline = time.time() + 20
        while time.time() < deadline and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        (Path(self.tmp) / "STOP").write_text("stop", encoding="utf-8")
        (Path(self.tmp) / "pause_before_commit.go").write_text("1", encoding="utf-8")
        worker.join(timeout=20)
        self.assertFalse(worker.is_alive())
        completion = (result.get("consumed") or {}).get("completion") or {}
        self.assertNotEqual(completion.get("outcome"), "COMPLETED_READ_ONLY")
        self.assertNotEqual(self.loop.queue().get(self.task_id).get("state"), "COMPLETED")
