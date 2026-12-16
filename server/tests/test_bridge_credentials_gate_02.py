"""Operational Gate 02 / Decision 1 - individual bridge credentials from the existing CredentialVault + integrity anchor in a distinct perimeter.
ISOLATED: tmp paths, SYNTHETIC owner session, synthetic keys generated at test time, FakeBackend except where DPAPI is the point. No production
credential, no global Windows configuration, nothing wired into a service."""
import hashlib
import hmac
import os
import time
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401 - first: puts the `core` package on sys.path
from jarvis_v1 import credential_vault as cv
from jarvis_v1 import principal_admission as pa
from jarvis_v1.bridge_admission import GuardedAdmission, admit_checked, inventory, payload
from jarvis_v1.bridge_credentials import BridgeKeyring, LedgerWitness, ProtectedAnchor, VaultAdmission
from orchestrator_v1.core.ledger import EventLedger
from test_recomposition_credential_vault import FakeBackend, _owner
from test_research_review_01 import session

SERVER = Path(__file__).resolve().parents[1]
dpapi = pytest.mark.skipif(os.name != "nt", reason="real DPAPI only on Windows")


class World:
    def __init__(self, tmp, backend=None):
        self.tmp = Path(tmp)
        self.root = self.tmp / "replay"
        self.root.mkdir()
        self.owner = _owner()
        self.intruder = session("somebody-else", kinds=("vault",))
        self.vault = cv.CredentialVault(self.tmp / "vault.json", backend or FakeBackend())
        self.keyring = BridgeKeyring(self.vault)
        self.adm = VaultAdmission(self.root, self.keyring, lambda: 1000)
        self.ledger = EventLedger(str(self.tmp / "ledger.jsonl"))
        self.witness = LedgerWitness(self.ledger)
        self.anchor = ProtectedAnchor(self.tmp / "anchor-perimeter" / "anchor.bin", self.root, backend or FakeBackend(), self.witness)
        self.anchor.path.parent.mkdir()
        self.n = 0

    def start(self):
        self.anchor.initialise(self.owner, inventory(self.root))
        return self

    def request(self, agent, key_hex, nonce=None, timestamp=1000):
        self.n += 1
        req = dict(agent=agent, method="POST", path="/fixture", timestamp=timestamp, nonce=nonce or "gate02-nonce-%08d" % self.n, body=b"{}")
        req["signature"] = hmac.new(bytes.fromhex(key_hex), payload(**req), hashlib.sha256).hexdigest()
        return req

    def admit(self, req):
        return admit_checked(self.adm, self.anchor, **req)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path).start()


# ------------------------------------------------------------------ individual credentials
def test_an_issued_key_admits_exactly_its_agent_and_its_replay_is_refused(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    req = w.request("a", key)
    assert w.admit(req) is True
    with pytest.raises(PermissionError, match="replay"):
        w.admit(req)


def test_keys_are_individual_and_one_agents_key_cannot_sign_for_another(w):
    _, ka = w.keyring.issue(w.owner, "a", 600)
    _, kb = w.keyring.issue(w.owner, "b", 600)
    assert ka != kb
    assert w.admit(w.request("b", kb)) is True
    with pytest.raises(PermissionError, match="signature"):
        w.admit(w.request("b", ka))


def test_no_key_means_no_admission_and_never_a_fallback(w):
    with pytest.raises(PermissionError, match="identity"):
        w.admit(w.request("a", "ab" * 48))
    assert w.adm.keys == {}


def test_unknown_agents_create_no_vault_state(w):
    before = w.vault.describe()
    for i in range(15):
        with pytest.raises(PermissionError):
            w.admit(w.request("ghost", "cd" * 48, nonce="ghost-nonce-%08d" % i))
    assert w.vault.describe() == before


def test_expiry_is_enforced(w):
    _, key = w.keyring.issue(w.owner, "a", 0.3)
    assert w.admit(w.request("a", key)) is True
    time.sleep(0.4)
    with pytest.raises(PermissionError, match="identity"):
        w.admit(w.request("a", key))


def test_revocation_is_immediate_even_with_a_cached_lease(w):
    entry, key = w.keyring.issue(w.owner, "a", 600)
    assert w.admit(w.request("a", key)) is True                   # lease now cached by the admission
    assert w.vault.revoke(w.owner, entry) is True
    with pytest.raises(PermissionError, match="identity"):
        w.admit(w.request("a", key))


def test_rotation_replaces_the_key_at_once_and_revokes_the_old_one(w):
    old_entry, old = w.keyring.issue(w.owner, "a", 600)
    assert w.admit(w.request("a", old)) is True
    new_entry, new = w.keyring.rotate(w.owner, "a", 600)
    assert new_entry != old_entry and new != old
    with pytest.raises(PermissionError, match="signature"):         # the cached lease is dead; the NEW key is now the only one, the old signature fails
        w.admit(w.request("a", old))
    assert w.admit(w.request("a", new)) is True
    assert w.keyring.active_entries("a") == [new_entry]


def test_agent_wide_suspension_stops_one_agent_only(w):
    _, ka = w.keyring.issue(w.owner, "a", 600)
    _, ka2 = w.keyring.issue(w.owner, "a", 600)
    _, kb = w.keyring.issue(w.owner, "b", 600)
    assert w.keyring.suspend(w.owner, "a") == 2
    for key in (ka, ka2):
        with pytest.raises(PermissionError):
            w.admit(w.request("a", key))
    assert w.admit(w.request("b", kb)) is True


def test_only_an_authenticated_owner_session_manages_keys(w):
    for call in (lambda: w.keyring.issue(w.intruder, "a", 600), lambda: w.keyring.rotate(w.intruder, "a", 600),
                 lambda: w.keyring.suspend(w.intruder, "a")):
        with pytest.raises(cv.VaultDenied):
            call()
    assert w.vault.describe()["entries"] == []


def test_the_key_material_never_appears_in_the_vault_description_or_the_file(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    assert key not in repr(w.vault.describe())
    assert key.encode() not in (w.tmp / "vault.json").read_bytes()


def test_a_corrupted_or_short_stored_key_is_refused_not_used(w):
    entry, _ = w.keyring.issue(w.owner, "a", 600)
    w.vault.deposit(w.owner, service_id="bridge-short", capabilities=["bridge-sign"], secret="abcd", ttl_s=600)
    with pytest.raises(PermissionError, match="identity"):
        w.admit(w.request("short", "abcd" * 24))


@dpapi
def test_real_dpapi_roundtrip_for_a_synthetic_bridge_key(tmp_path):
    w2 = World(tmp_path, backend=cv.default_backend()).start()
    _, key = w2.keyring.issue(w2.owner, "a", 600)
    assert w2.admit(w2.request("a", key)) is True
    assert key.encode() not in (tmp_path / "vault.json").read_bytes()


# ------------------------------------------------------------------ anchor in a distinct perimeter
def test_the_anchor_is_not_stored_as_the_plain_digest(w):
    assert inventory(w.root).encode() not in w.anchor.path.read_bytes()


def test_anchor_must_live_outside_the_replay_store(tmp_path):
    x = World(tmp_path)
    for bad in (x.root / "anchor.bin", x.root / "sub" / "anchor.bin"):
        with pytest.raises(PermissionError, match="anchor location"):
            ProtectedAnchor(bad, x.root, FakeBackend(), x.witness)


def test_a_service_or_other_principal_cannot_initialise_or_recover_the_anchor(tmp_path):
    x = World(tmp_path)
    with pytest.raises(PermissionError, match="owner required"):
        x.anchor.initialise(x.intruder, inventory(x.root))
    x.start()
    with pytest.raises(PermissionError, match="owner required"):
        x.anchor.recover(x.intruder, inventory(x.root))
    with pytest.raises(PermissionError, match="already initialised"):
        x.anchor.initialise(x.owner, inventory(x.root))


def test_rollback_of_the_anchor_file_alone_is_detected(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    snapshot = w.anchor.path.read_bytes()
    assert w.admit(w.request("a", key)) is True
    w.anchor.path.write_bytes(snapshot)                             # attacker restores the older anchor
    with pytest.raises(PermissionError, match="witness mismatch"):
        w.admit(w.request("a", key))


def test_rollback_of_the_witness_alone_is_detected(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    assert w.admit(w.request("a", key)) is True
    (w.tmp / "ledger.jsonl").write_bytes(b"")                       # attacker truncates the second store
    with pytest.raises(PermissionError, match="witness mismatch"):
        w.admit(w.request("a", key))


def test_rollback_of_the_replay_store_alone_is_detected_and_replays_stay_refused(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    req = w.request("a", key)
    assert w.admit(req) is True
    for marker in w.root.glob("*.used"):
        marker.unlink()                                             # attacker deletes the replay markers to replay the request
    with pytest.raises(PermissionError, match="inventory mismatch"):
        w.admit(req)


def test_a_crash_between_anchor_and_witness_blocks_until_the_owner_recovers(w, monkeypatch):
    _, key = w.keyring.issue(w.owner, "a", 600)
    real = w.witness.record

    def die(*args, **kwargs):
        raise OSError("crash")
    monkeypatch.setattr(w.witness, "record", die)
    with pytest.raises(OSError):
        w.admit(w.request("a", key))
    monkeypatch.setattr(w.witness, "record", real)
    with pytest.raises(PermissionError, match="witness mismatch"):
        w.admit(w.request("a", key))                                # blocked: fail closed
    with pytest.raises(PermissionError, match="owner required"):
        w.anchor.recover(w.intruder, inventory(w.root))
    w.anchor.recover(w.owner, inventory(w.root))                    # explicit, owner-authorised, logged
    assert w.admit(w.request("a", key)) is True
    reasons = [e["payload"].get("reason") for e in w.ledger.read_for_task("bridge-anchor")]
    assert "recover" in reasons            # Gate 03 / D2: dedicated event with an enumerated reason, no free text


def test_an_anchor_built_for_another_replay_store_is_refused(w, tmp_path):
    other = tmp_path / "other-root"
    other.mkdir()
    foreign = ProtectedAnchor(tmp_path / "elsewhere" / "anchor.bin", other, FakeBackend(), LedgerWitness(w.ledger))
    _, key = w.keyring.issue(w.owner, "a", 600)
    with pytest.raises(PermissionError, match="anchor root"):
        admit_checked(w.adm, foreign, **w.request("a", key))


def test_the_bridge_adapter_accepts_a_protected_anchor(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    guarded = GuardedAdmission(w.adm, w.anchor)
    r = w.request("a", key)
    assert guarded(bridge_id="a", method=r["method"], path=r["path"], timestamp=r["timestamp"], nonce=r["nonce"], body=r["body"],
                   signature=r["signature"]) is True


@dpapi
def test_real_dpapi_binds_the_anchor_to_its_own_path(tmp_path):
    x = World(tmp_path, backend=cv.default_backend()).start()
    moved = ProtectedAnchor(tmp_path / "other-perimeter" / "anchor.bin", x.root, cv.default_backend(), LedgerWitness(x.ledger))
    moved.path.parent.mkdir()
    moved.path.write_bytes(x.anchor.path.read_bytes())              # the file copied into another place cannot be unprotected there
    with pytest.raises(PermissionError, match="anchor unreadable"):
        moved.expected()


# ------------------------------------------------------------------ no production wiring
def test_nothing_in_production_imports_the_credential_bridge():
    import re
    pattern = re.compile(r"^\s*(from\s+\S*bridge_credentials\s+import|import\s+\S*bridge_credentials|from\s+jarvis_v1\s+import\s+[^\n#]*bridge_credentials)",
                         re.M)
    offenders = []
    for path in SERVER.rglob("*.py"):
        parts = {p.lower() for p in path.parts}
        if "tests" in parts or path.name == "bridge_credentials.py" or "__pycache__" in parts or ".git" in parts:
            continue
        try:
            if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                offenders.append(str(path.relative_to(SERVER)))
        except OSError:
            continue
    # TC-05 / B: the ONE sanctioned importer is the opt-in composition module (default OFF, fail closed); nothing else may import the credential bridge
    assert [o.replace(chr(92), '/') for o in offenders] == ['jarvis_v1/bridge_identity.py']
