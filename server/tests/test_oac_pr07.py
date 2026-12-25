"""PR07 minimum authenticated productive closure. Isolated fixtures are not real VEGETA authentication."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


class _PR07(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexus_pr07_")
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        from jarvis_v1.minimum import review_bridge, common, loop
        from jarvis_v1 import principal_admission as pa
        from jarvis_v1 import service_delegation as sd
        from oac_pr07_fixture import owner_session, queue_live_claim, task_bound_vegeta, write_allowlist
        self.bridge, self.common, self.loop, self.pa, self.sd = review_bridge, common, loop, pa, sd
        self.owner = owner_session(pa)
        self.store = sd.DelegationStore(Path(self.tmp) / "delegations.json")
        self.task_id, self.token, self.attempt = queue_live_claim(loop, pa)
        self.prepared = review_bridge.prepare_readonly_attempt(self.attempt, claim_token=self.token)
        self.packet = dict(self.prepared["snapshot"], verdict="APPROVE")
        self._vegeta = task_bound_vegeta
        self.write_allowlist = write_allowlist

    def tearDown(self):
        os.environ.pop("NEXUS_MIN_STATE", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vegeta(self, ttl=120):
        return self._vegeta(self.sd, self.store, self.owner, self.loop, self.task_id, self.token, ttl=ttl)

    def test_r02_unbound_expired_scope_tenant_owner_implementer_csrf_session(self):
        unbound = self.sd.issue(self.store, self.owner, service_id="vegeta", kinds=["independent_review"], ttl_s=120)
        principal = self.sd.admit_from_delegation(self.store, unbound.secret, kinds=["independent_review"])
        self.assertEqual(self.bridge.submit_review(principal, self.packet)["reason"], "DELEGATION_NOT_TASK_BOUND")
        self.assertEqual(self.bridge.submit_review(self.owner, self.packet)["reason"], "REVIEWER_NOT_INDEPENDENT")
        session = self.pa.admit_from_session(
            "synthetic", lambda _: {"sub": "reviewer-a", "jti": "sess-a", "exp": time.time() + 300},
            kinds=["independent_review"])
        self.assertEqual(self.bridge.submit_review(session, self.packet)["reason"], "REVIEWER_ROLE_NOT_AUTHORIZED")
        self.write_allowlist(self.common, "reviewer-a", self.task_id, self.owner.tenant_id)
        allowed = self.bridge.submit_review(session, self.packet)
        self.assertTrue(allowed["accepted"])
        self.assertFalse(allowed["execution_authorized"])

    def test_r03_snapshot_pins_and_scope_before_io(self):
        reads = []
        real_read = Path.read_bytes

        def spy(path, *a, **k):
            reads.append(str(path))
            return real_read(path, *a, **k)

        with patch.object(Path, "read_bytes", spy):
            with self.assertRaises(self.bridge.ReviewRefused) as ctx:
                self.bridge.server_snapshot("OAC-999", 1)
            self.assertEqual(ctx.exception.reason, "REVIEW_TARGET_INVALID")
            with self.assertRaises(self.bridge.ReviewRefused):
                self.bridge.server_snapshot("OAC-011", True)
        self.assertFalse(any("OAC-001.OAC-001-C1.json" in p for p in reads))
        _, principal = self.vegeta()
        with self.assertRaises(self.bridge.ReviewRefused) as prep:
            self.bridge.prepare_readonly_attempt(self.attempt)
        self.assertEqual(prep.exception.reason, "PREPARATION_CANNOT_REPLACE_LIVE_CLAIM")
        stored = self.common.read_json(Path(self.tmp) / "review_attempts" / "OAC-011" / "1.json", {})
        live = dict(stored)
        stored["binding_kind"] = "PREPARATION_ONLY"
        self.common.atomic_write_json(Path(self.tmp) / "review_attempts" / "OAC-011" / "1.json", stored)
        refused = self.bridge.submit_review(principal, dict(self.packet, verdict="APPROVE"))
        self.assertEqual(refused["reason"], "PREPARATION_NOT_LIVE_CLAIM")
        self.common.atomic_write_json(Path(self.tmp) / "review_attempts" / "OAC-011" / "1.json", live)
        current = dict(self.bridge.prepared_oac011(), title="changed benign fixture title")
        with patch.object(self.bridge, "prepared_oac011", return_value=current):
            self.assertEqual(self.bridge.submit_review(principal, self.packet)["reason"], "CURRENT_CONTRACT_MISMATCH")
        self.assertNotEqual(self.packet["oid"], self.packet["git_oid"])
        self.assertEqual(len(self.packet["git_oid"]), 40)

    def test_r04_claim_failures_are_closed(self):
        _, principal = self.vegeta()
        self.assertTrue(self.loop.queue().release_claim(self.task_id, self.token))
        self.assertEqual(self.bridge.submit_review(principal, self.packet)["reason"] in
                         ("LIVE_CLAIM_REQUIRED", "CLAIM_INVALID_OR_REVOKED", "CLAIM_UNVERIFIABLE", "DELEGATION_INVALID",
                          "CLAIM_NO_LONGER_HELD"), True)
        missing = self.bridge.f2_readback("OAC-011", 1)
        self.assertFalse(missing.get("execution_authorized"))

    def test_r05_recorded_consumed_effect_complete_and_stop_blocks_terminal(self):
        _, principal = self.vegeta()
        submitted = self.bridge.submit_review(principal, self.packet)
        self.assertEqual(submitted["state"], "REVIEW_RECORDED_NOT_AUTHORIZING")
        f2 = self.bridge.f2_readback("OAC-011", 1)
        self.assertTrue(f2["review_recorded"])
        self.assertFalse(f2["review_consumed"])
        self.assertFalse(f2["execution_authorized"])
        self.assertFalse(self.bridge.current_authorization(principal, "OAC-011", 1)["execution_authorized"])
        consumed = self.bridge.consume_review(principal, "OAC-011", 1)
        self.assertEqual(consumed["state"], "REVIEW_CONSUMED_FOR_THIS_ATTEMPT")
        self.assertFalse(self.bridge.f2_readback("OAC-011", 1)["execution_authorized"])
        auth = self.bridge.current_authorization(principal, "OAC-011", 1)
        self.assertTrue(auth["execution_authorized"])
        (Path(self.tmp) / "STOP").write_text("stop", encoding="utf-8")
        blocked = self.bridge.complete_readonly(principal, self.token)
        self.assertEqual(blocked["reason"], "STOP_PRESENT")
        self.assertNotEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        (Path(self.tmp) / "STOP").unlink()
        done = self.bridge.complete_readonly(principal, self.token)
        self.assertEqual(done["outcome"], "COMPLETED_READ_ONLY")
        again = self.bridge.complete_readonly(principal, self.token)
        self.assertTrue(again["idempotent"])
        self.assertEqual(self.loop.queue().get(self.task_id)["state"], "COMPLETED")
        prepared = json.loads((self.loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
        self.assertEqual(prepared["admission_status"], "PREPARED_NOT_ADMITTED")

    def test_r06_concurrent_consume_is_unique(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        results = []

        def run():
            results.append(self.bridge.consume_review(principal, "OAC-011", 1))

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r.get("accepted")), 2)
        lines = (Path(self.tmp) / "independent_review_consumes.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)

    def test_r07_new_process_readback_and_corrupt_journal_closed(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        env = os.environ.copy()
        env["NEXUS_MIN_STATE"] = self.tmp
        env["PYTHONPATH"] = str(SERVER)
        code = ("from jarvis_v1.minimum import review_bridge; "
                "import json; print(json.dumps(review_bridge.f2_readback('OAC-011', 1)))")
        proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env=env, cwd=str(SERVER))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        f2 = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(f2["accepted"])
        self.assertFalse(f2["review_consumed"])
        self.assertFalse(f2["execution_authorized"])
        (Path(self.tmp) / "independent_reviews.jsonl").write_text("{bad\n", encoding="utf-8")
        self.assertEqual(self.bridge.f2_readback("OAC-011", 1)["reason"], "REVIEW_JOURNAL_CORRUPT")

    def test_r08_readonly_completion_has_zero_git_knowledge_premium(self):
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, self.packet)["accepted"])
        self.assertTrue(self.bridge.consume_review(principal, "OAC-011", 1)["accepted"])
        head_before = subprocess.run(["git", "-C", str(self.loop.REPO_ROOT), "rev-parse", "HEAD"],
                                     capture_output=True, text=True).stdout.strip()
        done = self.bridge.complete_readonly(principal, self.token)
        self.assertEqual(done["outcome"], "COMPLETED_READ_ONLY")
        self.assertFalse(done["completion"]["git_write"])
        self.assertFalse(done["completion"]["knowledge_promotion"])
        head_after = subprocess.run(["git", "-C", str(self.loop.REPO_ROOT), "rev-parse", "HEAD"],
                                    capture_output=True, text=True).stdout.strip()
        self.assertEqual(head_before, head_after)
        self.assertFalse((Path(self.tmp) / "knowledge").exists())

    def test_r09_other_mission_and_action_blocked(self):
        _, principal = self.vegeta()
        self.assertEqual(self.bridge.submit_review(principal, dict(self.packet, mission_id="MA-001"))["reason"],
                         "REVIEW_TARGET_INVALID")
        from jarvis_v1.minimum import integrity
        rec = dict(self.loop.queue().get(self.task_id), action="minimum_loop")
        with self.assertRaises(integrity.AdmissionRefused):
            integrity.admit(rec, token=self.token, mission=None, stop_requested=False)

    def test_r01_isolated_http_submit_consume_f2(self):
        from oac_pr07_isolated_server import serve
        _, principal = self.vegeta()
        issued, _ = self.vegeta()
        httpd = serve(self.store)
        try:
            port = httpd.server_address[1]
            before = self.bridge.f2_readback("OAC-011", 1)
            self.assertFalse(before.get("accepted"))
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/jarvis/minimum/independent-review" % port,
                data=json.dumps(self.packet).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Nexus-Delegation": issued.secret},
                method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                submitted = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(submitted["accepted"])
            self.assertFalse(submitted["execution_authorized"])
            mid = self.bridge.f2_readback("OAC-011", 1)
            self.assertTrue(mid["review_recorded"])
            self.assertFalse(mid["execution_authorized"])
            creq = urllib.request.Request(
                "http://127.0.0.1:%d/api/jarvis/minimum/independent-review/consume" % port,
                data=json.dumps({"mission_id": "OAC-011", "attempt": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Nexus-Delegation": issued.secret},
                method="POST")
            with urllib.request.urlopen(creq, timeout=10) as resp:
                consumed = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(consumed["accepted"])
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/api/jarvis/minimum/independent-review/f2?mission_id=OAC-011&attempt=1" % port,
                    timeout=10) as resp:
                f2 = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(f2["accepted"])
            self.assertTrue(f2["review_consumed"])
            self.assertFalse(f2["execution_authorized"])
            self.assertEqual(f2["gate"], "CLOSED")
            csrf = urllib.request.Request(
                "http://127.0.0.1:%d/api/jarvis/minimum/independent-review" % port,
                data=json.dumps(self.packet).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": "nexus_session=fixture"},
                method="POST")
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(csrf, timeout=10)
            self.assertEqual(denied.exception.code, 403)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_coordinator_cycle_awaits_review_then_completes_readonly(self):
        os.environ["NEXUS_MIN_STATE"] = self.tmp
        # Recreate queue path already claimed by fixture; coordinator acquire may see RUNNING live holder.
        out = self.bridge.run_readonly_coordinator(self.token)
        self.assertEqual(out["outcome"], "AWAITING_AUTHENTICATED_REVIEW")
        _, principal = self.vegeta()
        self.assertTrue(self.bridge.submit_review(principal, dict(self.bridge.server_snapshot("OAC-011", 1), verdict="APPROVE"))["accepted"])
        self.assertTrue(self.bridge.consume_review(principal, "OAC-011", 1)["accepted"])
        done = self.bridge.complete_readonly(principal, self.token)
        self.assertEqual(done["outcome"], "COMPLETED_READ_ONLY")
        f2 = self.bridge.f2_readback("OAC-011", 1)
        self.assertTrue(f2["review_consumed"])
        self.assertFalse(f2["execution_authorized"])
