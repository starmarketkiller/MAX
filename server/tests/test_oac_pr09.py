"""PR09 authority lifecycle and terminal closure. Fixture identity is not real VEGETA or OWNER admission."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _PR09(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr09_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        os.environ["NEXUS_SERVICE_DELEGATIONS"] = str(Path(self.tmp) / "delegations.json")
        from jarvis_v1.minimum import review_bridge, common, loop, integrity
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta, write_allowlist
        self.bridge, self.common, self.loop, self.integrity = review_bridge, common, loop, integrity
        self.pa, self.sd = pa, sd
        self.owner = owner_session(pa, "pr09-owner")
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta
        self.write_allowlist = write_allowlist

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        os.environ.pop("NEXUS_OAC011_ADMISSION_TTL_S", None)
        os.environ.pop("NEXUS_SERVICE_DELEGATIONS", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_unclaimed_prepare_refuses_before_donor_io(self):
        other = tempfile.mkdtemp(prefix="nexus_pr09_preclaim_")
        os.environ["NEXUS_MIN_STATE"] = other
        reads = []
        real_read = Path.read_bytes

        def spy(path, *a, **k):
            reads.append(str(path))
            return real_read(path, *a, **k)

        try:
            self.bridge.admit_owner_readonly(self.owner)
            with patch.object(Path, "read_bytes", spy):
                with self.assertRaises(self.bridge.ReviewRefused) as ctx:
                    self.bridge.prepare_readonly_attempt(1)
                self.assertEqual(ctx.exception.reason, "LIVE_CLAIM_REQUIRED")
            self.assertFalse(any("OAC-001.OAC-001-C1.json" in p for p in reads))
        finally:
            os.environ["NEXUS_MIN_STATE"] = self.tmp
            shutil.rmtree(other, ignore_errors=True)

    def test_grant_identity_survives_claim_bind_and_integrity(self):
        grant = self.bridge.require_owner_admission()
        grant_id, grant_mac = grant["grant_id"], grant["grant_mac"]
        bound = self.bridge.require_owner_admission(claim_token=self.token, attempt=self.attempt)
        self.assertEqual(bound["grant_id"], grant_id)
        self.assertEqual(bound["grant_mac"], grant_mac)
        self.assertEqual(bound["claim_token_sha256"], self.prepared["snapshot"]["claim_token_sha256"])
        stored = json.loads((Path(self.tmp) / "oac011_owner_admission.json").read_text(encoding="utf-8"))
        self.assertNotIn("claim_token_sha256", stored)
        rec = self.loop.queue().get(self.task_id)
        self.assertTrue(self.integrity.admit(rec, token=self.token, mission=None, stop_requested=False))

    def test_expired_and_revoked_grant_are_refused(self):
        os.environ["NEXUS_OAC011_ADMISSION_TTL_S"] = "0.01"
        self.bridge.admit_owner_readonly(self.owner)
        time.sleep(0.05)
        with self.assertRaises(self.bridge.ReviewRefused) as expired:
            self.bridge.require_owner_admission()
        self.assertEqual(expired.exception.reason, "OWNER_ADMISSION_EXPIRED")
        os.environ.pop("NEXUS_OAC011_ADMISSION_TTL_S", None)
        self.bridge.admit_owner_readonly(self.owner)
        self.bridge.revoke_owner_readonly(self.owner)
        with self.assertRaises(self.bridge.ReviewRefused) as revoked:
            self.bridge.require_owner_admission()
        self.assertEqual(revoked.exception.reason, "OWNER_ADMISSION_REVOKED")

    def test_terminal_success_requires_authentic_receipt(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_transition"
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertEqual(consumed["completion"]["reason"], "COMPLETION_INTERRUPTED")
        self.assertEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        self.assertFalse((Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.json").exists())
        replay = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertTrue(replay["accepted"])
        self.assertEqual(replay["completion"]["outcome"], "COMPLETED_READ_ONLY")
        done = json.loads((Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.json").read_text(encoding="utf-8"))
        self.assertEqual(done["state"], "COMPLETED_READ_ONLY")
        self.assertEqual(done["attempt"], 1)
        missing = self.bridge.reconcile_readonly_completion(self.token, principal=principal)
        self.assertEqual(missing["outcome"], "COMPLETED_READ_ONLY")
        (Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.json").write_text("{}", encoding="utf-8")
        (Path(self.tmp) / "readonly_completions" / "OAC-011" / "1.intent.json").write_text("{}", encoding="utf-8")
        broken = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertFalse(broken.get("accepted"))
        self.assertNotEqual((broken.get("completion") or {}).get("outcome"), "COMPLETED_READ_ONLY")

    def test_review_lifetime_checked_at_effect(self):
        issued, principal = self.vegeta(ttl=1)
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        self.assertTrue(self.bridge.consume_review(principal, "OAC-011", 1)["accepted"])
        session = self.pa.admit_from_session(
            "synthetic", lambda _: {"sub": "reviewer-a", "jti": "pr09-sess", "exp": time.time() + 300},
            kinds=["independent_review"])
        self.write_allowlist(self.common, "reviewer-a", self.task_id, self.owner.tenant_id)
        expired = dict(session.describe(), proof_kind="SESSION", valid_until=time.time() - 1)
        with self.assertRaises(self.bridge.ReviewRefused) as expired_ctx:
            self.bridge._reviewer_still_valid({"reviewer": expired}, self.prepared["snapshot"])
        self.assertEqual(expired_ctx.exception.reason, "SESSION_EXPIRED")
        self.sd.revoke(self.store, self.owner, issued.delegation_id)
        with self.assertRaises(self.bridge.ReviewRefused) as revoked:
            self.bridge._reviewer_still_valid({"reviewer": principal.describe()}, self.prepared["snapshot"])
        self.assertEqual(revoked.exception.reason, "DELEGATION_REVOKED")

    def test_simulated_interrupt_then_coordinator_resume(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_intent"
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertEqual(consumed["completion"]["reason"], "COMPLETION_INTERRUPTED")
        os.environ.pop("NEXUS_MIN_CRASH_AFTER", None)
        resumed = self.bridge.run_readonly_coordinator(self.token)
        self.assertEqual(resumed["outcome"], "COMPLETED_READ_ONLY")
        self.assertEqual(resumed.get("interruption_kind", "SIMULATED_INTERRUPTION_SAME_PROCESS"),
                         "SIMULATED_INTERRUPTION_SAME_PROCESS")

    def test_real_process_death_then_coordinator_resume(self):
        state = tempfile.mkdtemp(prefix="nexus_pr09_death_")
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
             "from jarvis_v1.minimum import loop; import json; print(json.dumps(loop.run_mission()))"],
            capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(resume.returncode, 0, resume.stderr)
        out = json.loads(resume.stdout.strip().splitlines()[-1])
        self.assertEqual(out["outcome"], "COMPLETED_READ_ONLY")
        lineage = (Path(state) / "recovery_lineage.jsonl").read_text(encoding="utf-8")
        self.assertIn("READONLY_CLAIM_RESUME", lineage)
        shutil.rmtree(state, ignore_errors=True)
