"""Operational Integration Gate 01 - Agent Bridge protocol-v2 admission, integrated from isolated candidates Security03/04/06/07.

Ported tests: Security03 (8), Security04 (3, real child processes), Security06 (8), Security07 (8, fixture rebuilt without the cache stack)
plus the wiring tests on the ORIGINAL LocalAgentBridgeV1 (default unchanged, strict mode = no downgrade). Synthetic keys and identities only."""
import hashlib
import hmac
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401 - first: puts the `core` package on sys.path
from jarvis_v1 import bridge_admission as ba
from jarvis_v1 import principal_admission as pa
from jarvis_v1 import service_delegation as sd
from jarvis_v1.protective_state import ProtectiveState
from jarvis_v1.bridge_admission import Admission, GuardedAdmission, admit_checked, admit_delegated, inventory, payload, request_kind
from test_durable_queue_dispatcher_v1 import manifest
from test_research_review_01 import make_world, session

SERVER = str(Path(__file__).resolve().parents[1])
CHILD = Path(__file__).with_name("bridge_admission_child_gate_01.py")
KEYS = {"a": b"a" * 48, "b": b"b" * 48}


def signed(agent="a", nonce="fixture-nonce-0001", timestamp=1000, body=b"{}", path="/fixture", keys=KEYS):
    req = dict(agent=agent, method="POST", path=path, timestamp=timestamp, nonce=nonce, body=body)
    req["signature"] = hmac.new(keys[agent], payload(**req), hashlib.sha256).hexdigest()
    return req


# ------------------------------------------------------------------ Security03: admission
class TestAdmission(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.a = self.make()
        self.req = signed()

    def make(self):
        return Admission(self.root, KEYS, lambda: 1000)

    def test_valid(self):
        self.assertTrue(self.a.verify(**self.req))

    def test_replay(self):
        self.a.verify(**self.req)
        with self.assertRaises(PermissionError):
            self.a.verify(**self.req)

    def test_reopen(self):
        self.a.verify(**self.req)
        with self.assertRaises(PermissionError):
            self.make().verify(**self.req)                    # the replay record is on disk, not in memory

    def test_identity(self):
        with self.assertRaises(PermissionError):
            self.a.verify(**dict(self.req, agent="b"))         # agent is inside the signed payload

    def test_altered(self):
        with self.assertRaises(PermissionError):
            self.a.verify(**dict(self.req, body=b"x"))

    def test_stale(self):
        self.a.clock = lambda: 1100
        with self.assertRaises(PermissionError):
            self.a.verify(**self.req)

    def test_shared_key(self):
        with self.assertRaises(PermissionError):
            Admission(self.root, {"a": b"a" * 48, "b": b"a" * 48}, lambda: 1000)       # two agents sharing one key

    def test_unknown(self):
        with self.assertRaises(PermissionError):
            self.a.verify(**dict(self.req, agent="c"))


# ------------------------------------------------------------------ Security04: real child processes
class TestProcesses(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def cmd(self, agent="a", mode="single"):
        return [sys.executable, "-B", str(CHILD), SERVER, str(self.root), agent, mode]

    def run_child(self, agent="a"):
        return subprocess.run(self.cmd(agent), capture_output=True, text=True, timeout=30)

    def test_restart(self):
        a, b = self.run_child(), self.run_child()
        self.assertEqual((a.returncode, b.returncode), (0, 2), (a.stderr, b.stderr))
        self.assertIn("REPLAY_DENIED", b.stdout)

    def test_distinct_identities(self):
        self.assertEqual(self.run_child("a").returncode, 0)
        self.assertEqual(self.run_child("b").returncode, 0)
        self.assertEqual(len(list(self.root.glob("*.used"))), 2)

    def test_concurrent(self):
        children = []
        try:
            for _ in range(2):
                children.append(subprocess.Popen(self.cmd(mode="race"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            (self.root / "go").touch()
            outputs = [p.communicate(timeout=30) for p in children]
            self.assertEqual(sorted(p.returncode for p in children), [0, 2], outputs)
            self.assertEqual(len(list(self.root.glob("*.used"))), 1)
        finally:
            for p in children:
                if p.poll() is None:
                    p.kill()
                    p.wait()


# ------------------------------------------------------------------ Security06: integrity guard
class TestIntegrity(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base = Path(t.name)
        self.root = base / "replay"
        self.root.mkdir()
        self.anchor = base / "anchor"
        self.anchor.write_text(inventory(self.root), encoding="ascii")
        self.a = Admission(self.root, KEYS, lambda: 1000)

    def admit(self, nonce="fixture-nonce-0001"):
        return admit_checked(self.a, self.anchor, **signed(nonce=nonce))

    def test_valid(self):
        self.assertTrue(self.admit())
        self.assertEqual(self.anchor.read_text(), inventory(self.root))

    def test_next(self):
        self.admit()
        self.assertTrue(self.admit("fixture-nonce-0002"))

    def test_deleted(self):
        self.admit()
        next(self.root.glob("*.used")).unlink()
        with self.assertRaises(PermissionError):
            self.admit()

    def test_corrupt(self):
        self.admit()
        next(self.root.glob("*.used")).write_bytes(b"")
        with self.assertRaises(PermissionError):
            self.admit("fixture-nonce-0002")

    def test_missing_anchor(self):
        self.anchor.unlink()
        with self.assertRaises(FileNotFoundError):
            self.admit()

    def test_rollback_root_only(self):
        self.admit()
        self.admit("fixture-nonce-0002")
        for marker in self.root.glob("*.used"):
            marker.unlink()
        with self.assertRaises(PermissionError):
            self.admit()

    def test_interrupted_publication(self):
        with patch("jarvis_v1.bridge_admission.os.replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.admit()
        with self.assertRaises(PermissionError):
            self.admit("fixture-nonce-0002")                  # crash between admit and anchor publication blocks the next admit

    def test_replay(self):
        self.admit()
        with self.assertRaises(PermissionError):
            self.admit()

    def test_anchor_inside_the_replay_root_is_refused(self):
        with self.assertRaises(PermissionError):
            admit_checked(self.a, self.root / "anchor", **signed())


# ------------------------------------------------------------------ Security07: delegated admission
class TestDelegated(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        user = pa.configured_owner_user()
        self.owner = session(user, kinds=("research_extraction", "coding_accelerator"))
        self.svc, _src = make_world(self.tmp, user=user)
        self.dest = "TASK_BRIDGE_DEST"
        self.svc.orchestrator.submit(manifest(self.dest, created_by=self.owner.subject, tenant_id=self.owner.tenant_id),
                                     action="check_file_hash", action_params={})
        record = self.svc.queue.claim_next("fixture")
        self.assertEqual(record["task_id"], self.dest)
        self.store = sd.DelegationStore(self.tmp / "grants.json")
        self.state = ProtectiveState(self.tmp / "stop.json")
        self.state.change(self.owner, "STOP", 0)
        self.state.change(self.owner, "RUN", 1)
        self.root = self.tmp / "replay"
        self.root.mkdir()
        self.anchor = self.tmp / "anchor"
        self.anchor.write_text(inventory(self.root), encoding="ascii")
        self.a = Admission(self.root, KEYS, lambda: 1000)
        self.ra, self.rb = signed("a"), signed("b")
        self.ga, self.gb = self.issue(self.ra), self.issue(self.rb)

    def issue(self, request, service=None):
        return sd.issue(self.store, self.owner, service_id=service or "bridge-" + request["agent"], kinds=[request_kind(request)],
                        ttl_s=30, queue=self.svc.queue, task_id=self.dest,
                        claim_token=self.svc.queue.get(self.dest)["dispatch_claim"]["token"])

    def read(self, request, grant, task=None):
        return admit_delegated(self.a, self.anchor, self.store, self.svc.queue, self.state, grant.secret, task or self.dest, request)

    def test_allowed(self):
        self.assertTrue(self.read(self.ra, self.ga))

    def test_selective_revoke(self):
        sd.revoke(self.store, self.owner, self.ga.delegation_id)
        self.assertFalse(self.read(self.ra, self.ga))
        self.assertTrue(self.read(self.rb, self.gb))          # revoking one delegation leaves the other identity alone

    def test_wrong_service(self):
        self.assertFalse(self.read(self.ra, self.issue(self.ra, "bridge-b")))

    def test_wrong_task(self):
        self.assertFalse(self.read(self.ra, self.ga, "OTHER"))

    def test_request_substitution(self):
        self.assertFalse(self.read(signed("a", "fixture-nonce-0002"), self.ga))

    def test_stop(self):
        self.state.change(self.owner, "STOP", 2)
        self.assertFalse(self.read(self.ra, self.ga))

    def test_revocation_during_admission(self):
        def revoke(*args, **kwargs):
            result = admit_checked(*args, **kwargs)
            sd.revoke(self.store, self.owner, self.ga.delegation_id)
            return result
        with patch("jarvis_v1.bridge_admission.admit_checked", side_effect=revoke):
            self.assertFalse(self.read(self.ra, self.ga))
        self.assertEqual(len(list(self.root.glob("*.used"))), 1)       # the consumed marker is kept after the late denial
        self.assertTrue(self.read(self.rb, self.gb))

    def test_replay(self):
        self.assertTrue(self.read(self.ra, self.ga))
        self.assertFalse(self.read(self.ra, self.ga))


class TestUnits(unittest.TestCase):
    def test_payload_binds_every_signed_field(self):
        base = dict(agent="a", method="POST", path="/p", timestamp=1, nonce="n" * 16, body=b"x")
        for field, other in (("agent", "b"), ("method", "GET"), ("path", "/q"), ("timestamp", 2), ("nonce", "m" * 16), ("body", b"y")):
            self.assertNotEqual(payload(**base), payload(**dict(base, **{field: other})), field)

    def test_inventory_refuses_corrupt_foreign_and_symlinked_entries(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "r"
            root.mkdir()
            empty = inventory(root)
            marker = root / ("0" * 64 + ".used")
            marker.write_bytes(b"something else")
            with self.assertRaises(PermissionError):
                inventory(root)                                    # a corrupt marker is refused by inventory itself, not only by the anchor
            marker.write_bytes(ba.MARKER_BODY)
            self.assertNotEqual(inventory(root), empty)
            marker.unlink()
            (root / "d.used").mkdir()
            with self.assertRaises(PermissionError):
                inventory(root)                                    # a marker that is not a regular file
            with self.assertRaises(PermissionError):
                inventory(Path(t) / "missing")


class TestProtectiveState(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name) / "state.json"
        self.owner = session(pa.configured_owner_user(), kinds=("research_extraction",))

    def test_missing_corrupt_and_malformed_state_read_as_stop(self):
        state = ProtectiveState(self.path)
        self.assertTrue(state.stopped() and state.read() == {"mode": "STOP", "generation": 0})
        for bad in ("not json", '{"mode":"RUN"}', '{"mode":"GO","generation":1}', '{"mode":"RUN","generation":0}',
                    '{"mode":"RUN","generation":true}', '{"mode":"RUN","generation":1,"x":1}'):
            self.path.write_text(bad, encoding="utf-8")
            self.assertTrue(state.stopped(), bad)

    def test_run_needs_an_initialised_stop_and_the_current_generation(self):
        state = ProtectiveState(self.path)
        with self.assertRaises(PermissionError):
            state.change(self.owner, "RUN", 0)                        # unknown state cannot jump to RUN
        state.change(self.owner, "STOP", 0)
        with self.assertRaises(PermissionError):
            state.change(self.owner, "RUN", 0)                        # stale generation
        self.assertEqual(state.change(self.owner, "RUN", 1), {"mode": "RUN", "generation": 2})
        self.assertFalse(state.stopped())

    def test_the_owner_session_is_rechecked_right_before_publishing(self):
        state = ProtectiveState(self.path)
        state.change(self.owner, "STOP", 0)
        real = sd._require_owner_session
        calls = []

        def second_call_fails(owner, now):
            calls.append(1)
            if len(calls) == 2:
                raise PermissionError("owner session ended")
            return real(owner, now)
        with patch("jarvis_v1.protective_state.sd._require_owner_session", side_effect=second_call_fails):
            with self.assertRaises(PermissionError):
                state.change(self.owner, "RUN", 1)
        self.assertEqual(state.read(), {"mode": "STOP", "generation": 1})            # nothing was published
        self.assertEqual([p.name for p in self.path.parent.iterdir() if p.suffix == ".tmp"], [])

    def test_only_an_owner_session_may_change_it(self):
        state = ProtectiveState(self.path)
        other = session("somebody-else", kinds=("research_extraction",))
        with self.assertRaises(Exception):
            state.change(other, "STOP", 0)
        self.assertFalse(self.path.exists())


# ------------------------------------------------------------------ wiring on the ORIGINAL LocalAgentBridgeV1
LEGACY_SECRET = "L" * 40


def bridge(tmp, admission=None, secret=LEGACY_SECRET, clock=lambda: 1000):
    from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
    svc, _ = make_world(tmp)
    return LocalAgentBridgeV1(svc.orchestrator, state_path=Path(tmp) / "bridge.json", secret=secret, clock=clock, admission=admission)


def legacy_signature(secret, method, path, timestamp, nonce, body):
    canonical = "\n".join([method.upper(), path, str(timestamp), nonce, hashlib.sha256(body).hexdigest()])
    return hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()


def legacy_call(b, bridge_id="a", nonce="legacy-nonce-000001", body=b"{}"):
    return b.verify_request(bridge_id=bridge_id, method="POST", path="/fixture", timestamp=1000, nonce=nonce, body=body,
                            signature=legacy_signature(LEGACY_SECRET, "POST", "/fixture", 1000, nonce, body))


def strict(tmp):
    root = Path(tmp) / "replay"
    root.mkdir()
    anchor = Path(tmp) / "anchor"
    anchor.write_text(inventory(root), encoding="ascii")
    return GuardedAdmission(Admission(root, KEYS, lambda: 1000), anchor), root


def v2_call(b, agent="a", nonce="fixture-nonce-0001", body=b"{}"):
    r = signed(agent, nonce, body=body)
    return b.verify_request(bridge_id=r["agent"], method=r["method"], path=r["path"], timestamp=str(r["timestamp"]), nonce=r["nonce"],
                            body=r["body"], signature=r["signature"])


def test_default_is_unchanged_legacy_shared_secret(tmp_path):
    b = bridge(tmp_path)
    assert b.admission is None and b.configured is True
    legacy_call(b)                                                   # accepted exactly as before
    with pytest.raises(PermissionError, match="replayed"):
        legacy_call(b)


def test_legacy_unconfigured_still_refuses(tmp_path):
    b = bridge(tmp_path, secret="")
    assert b.configured is False
    with pytest.raises(PermissionError, match="not configured"):
        legacy_call(b)


def test_strict_mode_accepts_a_v2_request_and_refuses_its_replay(tmp_path):
    adm, root = strict(tmp_path)
    b = bridge(tmp_path, admission=adm)
    v2_call(b)
    assert len(list(root.glob("*.used"))) == 1
    with pytest.raises(PermissionError):
        v2_call(b)


def test_strict_mode_never_falls_back_to_the_shared_secret(tmp_path):
    adm, root = strict(tmp_path)
    b = bridge(tmp_path, admission=adm)                              # the legacy secret IS configured on this bridge
    with pytest.raises(PermissionError):
        legacy_call(b)                                               # a perfectly valid legacy signature is refused
    assert not list(root.glob("*.used"))


def test_strict_mode_is_configured_even_without_a_legacy_secret(tmp_path):
    adm, _ = strict(tmp_path)
    assert bridge(tmp_path, admission=adm, secret="").configured is True


def test_strict_mode_binds_the_agent_identity(tmp_path):
    adm, _ = strict(tmp_path)
    b = bridge(tmp_path, admission=adm)
    r = signed("a")
    with pytest.raises(PermissionError):                             # agent a's signature presented as agent b
        b.verify_request(bridge_id="b", method="POST", path=r["path"], timestamp=str(r["timestamp"]), nonce=r["nonce"],
                         body=r["body"], signature=r["signature"])


def test_strict_mode_keeps_freshness_and_rate_limit_before_admission(tmp_path):
    adm, root = strict(tmp_path)
    b = bridge(tmp_path, admission=adm, clock=lambda: 2000)          # request signed at 1000 is stale at 2000
    with pytest.raises(PermissionError, match="stale"):
        v2_call(b)
    assert not list(root.glob("*.used"))                             # refused before any replay marker is reserved


def test_strict_mode_rate_limit_counts_only_admitted_requests(tmp_path):
    adm, _ = strict(tmp_path)
    b = bridge(tmp_path, admission=adm)
    b.max_requests_per_minute = 5
    for i in range(5):
        v2_call(b, nonce=f"fixture-nonce-{i:04d}")
    with pytest.raises(RuntimeError, match="rate limit"):
        v2_call(b, nonce="fixture-nonce-9999")
