"""TC-05 / B - per-agent bridge identity composed into the real LocalAgentBridgeV1 (opt-in, fail closed), with isolated TEST identities only.
No production key, no network, no model. The vault backend is the test fake; nothing here touches the operational vault."""
from __future__ import annotations

import ast
import hashlib
import hmac
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1.service import JarvisService  # noqa: E402,F401 - first: puts the `core` package on sys.path
from jarvis_v1 import bridge_identity as bi  # noqa: E402
from jarvis_v1 import credential_vault as cv  # noqa: E402
from jarvis_v1.bridge_admission import GuardedAdmission, inventory, payload  # noqa: E402
from jarvis_v1.bridge_credentials import BridgeKeyring, LedgerWitness, ProtectedAnchor  # noqa: E402
from orchestrator_v1.core.ledger import EventLedger  # noqa: E402
from test_bridge_authority_tc02 import CAP, build, job, waiting  # noqa: E402
from test_recomposition_credential_vault import FakeBackend, _owner  # noqa: E402

PATH = "/api/jarvis/local-bridge/claim"


class Layout:
    """base/replay, base/vault.json, base/anchor/anchor.bin - exactly what build_admission expects. Created by the TEST (= the owner's provisioning)."""

    def __init__(self, tmp, initialise=True):
        self.base = Path(tmp) / "identity"
        (self.base / "replay").mkdir(parents=True)
        (self.base / "anchor").mkdir()
        self.owner = _owner()
        self.backend = FakeBackend()
        self.vault = cv.CredentialVault(self.base / "vault.json", self.backend)
        self.keyring = BridgeKeyring(self.vault)
        self.ledger = EventLedger(str(Path(tmp) / "identity-ledger.jsonl"))
        self.n = 0
        if initialise:
            anchor = ProtectedAnchor(self.base / "anchor" / "anchor.bin", self.base / "replay", self.backend, LedgerWitness(self.ledger))
            anchor.initialise(self.owner, inventory(self.base / "replay"))

    def issue(self, agent, ttl=600):
        return self.keyring.issue(self.owner, agent, ttl)[1]

    def admission(self):
        return bi.build_admission(self.ledger, base_dir=self.base, backend=self.backend, clock=lambda: 1000, enable="1")

    def request(self, agent, key_hex, nonce=None, path=PATH):
        self.n += 1
        nonce = nonce or "tc05-nonce-%010d" % self.n
        body = b"{}"
        sig = hmac.new(bytes.fromhex(key_hex), payload(agent, "POST", path, 1000, nonce, body), hashlib.sha256).hexdigest()
        return dict(bridge_id=agent, method="POST", path=path, timestamp=1000, nonce=nonce, body=body, signature=sig)


@pytest.fixture
def lay(tmp_path):
    return Layout(tmp_path)


def secured_bridge(tmp_path, admission):
    orch, bridge = build(tmp_path)               # the bridge is built with a 48-char shared secret: it must NEVER be consulted once an admission is set
    bridge.admission = admission
    bridge.clock = lambda: 1000
    return orch, bridge


# ---- default: nothing changes ----------------------------------------------------------------------------------------------------------
def test_disabled_by_default_leaves_the_legacy_path_untouched(tmp_path, monkeypatch):
    monkeypatch.delenv(bi.ENABLE_ENV, raising=False)
    assert bi.build_admission(None) is None
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_I0")
    assert bridge.claim("pc-1", [CAP])["lease"]["identity"]["authenticated"] is False


@pytest.mark.parametrize("raw", [None, "", "0", "false", "no", "off", "maybe"])
def test_the_flag_is_opt_in(raw):
    assert bi.enabled(raw if raw is not None else "") is False


# ---- enabled but incomplete: fail closed, never a downgrade ---------------------------------------------------------------------------
def test_enabled_without_a_directory_denies_everything_and_never_falls_back_to_the_shared_secret(tmp_path):
    adm = bi.build_admission(None, enable="1", base_dir=None)
    assert isinstance(adm, bi.DenyAllAdmission) and adm.reason == "NOT_CONFIGURED"
    orch, bridge = secured_bridge(tmp_path, adm)
    with pytest.raises(PermissionError, match="identity"):
        bridge.verify_request(bridge_id="pc-1", method="POST", path=PATH, timestamp=1000, nonce="n" * 20, body=b"{}", signature="0" * 64)
    assert bridge.secret and len(bridge.secret) >= 32                           # a valid shared secret exists and is still refused


@pytest.mark.parametrize("missing,reason", [("replay", "MISSING_REPLAY_STORE"), ("vault.json", "MISSING_VAULT"), ("anchor", "MISSING_ANCHOR_PERIMETER")])
def test_every_missing_piece_denies_with_its_reason(tmp_path, missing, reason):
    lay = Layout(tmp_path)
    lay.issue("pc-1")
    target = lay.base / missing
    (target.unlink() if target.is_file() else __import__("shutil").rmtree(target))
    adm = lay.admission()
    assert isinstance(adm, bi.DenyAllAdmission) and adm.reason == reason
    with pytest.raises(PermissionError):
        adm(bridge_id="pc-1", method="POST", path=PATH, timestamp=1000, nonce="n" * 20, body=b"{}", signature="0" * 64)


def test_an_uninitialised_anchor_refuses_every_request(tmp_path):
    lay = Layout(tmp_path, initialise=False)
    key = lay.issue("pc-1")
    adm = lay.admission()
    assert isinstance(adm, GuardedAdmission)
    with pytest.raises(PermissionError):
        adm(**lay.request("pc-1", key))


def test_an_assembly_failure_is_a_refusal_never_a_fallback(tmp_path, monkeypatch):
    lay = Layout(tmp_path)
    lay.issue("pc-1")
    import jarvis_v1.bridge_credentials as bc
    monkeypatch.setattr(bc, "BridgeKeyring", lambda vault: (_ for _ in ()).throw(RuntimeError("boom")))
    adm = lay.admission()
    assert isinstance(adm, bi.DenyAllAdmission) and adm.reason == "ASSEMBLY_FAILED"


def test_building_the_admission_creates_nothing_on_disk(tmp_path):
    lay = Layout(tmp_path)
    before = sorted(str(p.relative_to(lay.base)) for p in lay.base.rglob("*"))
    lay.admission()
    assert sorted(str(p.relative_to(lay.base)) for p in lay.base.rglob("*")) == before


# ---- the real bridge with an authenticated identity -----------------------------------------------------------------------------------
def test_an_authenticated_claim_carries_the_verified_agent(tmp_path, lay):
    key = lay.issue("pc-1")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    bridge.require_authenticated_identity = True
    waiting(orch, "TASK_I1")
    bridge.verify_request(**lay.request("pc-1", key))
    lease = bridge.claim("pc-1", [CAP])["lease"]
    assert lease["identity"] == {"bridge_id": "pc-1", "authenticated": True, "scheme": "NEXUS-BRIDGE-2"}
    assert lease["task_digest"] == bridge._task_digest(job(bridge, "TASK_I1")) and lease["claim_id"] != lease["token"]


def test_one_agents_key_cannot_speak_for_another(tmp_path, lay):
    lay.issue("pc-1")
    k2 = lay.issue("pc-2")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    with pytest.raises(PermissionError):
        bridge.verify_request(**lay.request("pc-1", k2))                       # pc-2's key, claiming to be pc-1
    bridge.verify_request(**lay.request("pc-2", k2))


def test_a_replayed_request_is_refused(tmp_path, lay):
    key = lay.issue("pc-1")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    req = lay.request("pc-1", key)
    bridge.verify_request(**req)
    with pytest.raises(PermissionError, match="replay"):
        bridge.verify_request(**req)


def test_an_agent_without_a_credential_is_refused(tmp_path, lay):
    lay.issue("pc-1")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    with pytest.raises(PermissionError, match="identity"):
        bridge.verify_request(**lay.request("ghost", "ab" * 48))


def test_a_suspended_agent_is_refused_at_once_and_only_that_agent(tmp_path, lay):
    k1, k2 = lay.issue("pc-1"), lay.issue("pc-2")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    bridge.verify_request(**lay.request("pc-1", k1))
    assert lay.keyring.suspend(lay.owner, "pc-1") == 1
    with pytest.raises(PermissionError):
        bridge.verify_request(**lay.request("pc-1", k1))
    bridge.verify_request(**lay.request("pc-2", k2))


def test_a_rotated_key_replaces_the_old_one(tmp_path, lay):
    old = lay.issue("pc-1")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    bridge.verify_request(**lay.request("pc-1", old))
    new = lay.keyring.rotate(lay.owner, "pc-1", 600)[1]
    with pytest.raises(PermissionError):
        bridge.verify_request(**lay.request("pc-1", old))
    bridge.verify_request(**lay.request("pc-1", new))


def test_an_expired_key_is_refused(tmp_path, lay):
    import time
    key = lay.issue("pc-1", ttl=0.3)
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    bridge.verify_request(**lay.request("pc-1", key))
    time.sleep(0.4)
    with pytest.raises(PermissionError):
        bridge.verify_request(**lay.request("pc-1", key))


def test_a_revoked_pickup_and_a_suspended_agent_leave_no_usable_path(tmp_path, lay):
    key = lay.issue("pc-1")
    orch, bridge = secured_bridge(tmp_path, lay.admission())
    waiting(orch, "TASK_I2")
    bridge.verify_request(**lay.request("pc-1", key))
    lease = bridge.claim("pc-1", [CAP])["lease"]
    lay.keyring.suspend(lay.owner, "pc-1")
    assert bridge.revoke_pickup("TASK_I2", "AGENT_SUSPENDED") is True
    with pytest.raises(PermissionError):
        bridge.verify_request(**lay.request("pc-1", key, path="/api/jarvis/local-bridge/renew"))
    with pytest.raises(PermissionError):
        bridge.submit_result("TASK_I2", "pc-1", lease["token"], "r1", "x", {})


# ---- no secret anywhere ------------------------------------------------------------------------------------------------------------------
def test_key_material_never_reaches_the_ledger_the_state_or_the_witness(tmp_path, lay):
    key = lay.issue("pc-1")
    adm = lay.admission()
    orch, bridge = secured_bridge(tmp_path, adm)
    waiting(orch, "TASK_I3")
    bridge.verify_request(**lay.request("pc-1", key))
    bridge.claim("pc-1", [CAP])
    bi.config_witness(orch.ledger, adm)
    for text in (Path(orch.ledger.path).read_text(encoding="utf-8"), Path(bridge.state_path).read_text(encoding="utf-8"),
                 Path(lay.ledger.path).read_text(encoding="utf-8")):
        assert key not in text
    assert key.encode() not in (lay.base / "vault.json").read_bytes()


# ---- the configuration is witnessed ---------------------------------------------------------------------------------------------------------
def test_the_witness_records_disabled_enabled_and_deny_all(tmp_path, lay):
    ledger = EventLedger(str(tmp_path / "w.jsonl"))
    lay.issue("pc-1")                                    # a provisioned (test) identity: without any key the vault file does not exist -> DENY_ALL
    bi.config_witness(ledger, None)
    bi.config_witness(ledger, lay.admission())
    bi.config_witness(ledger, bi.DenyAllAdmission("MISSING_VAULT"))
    states = [(e["payload"]["state"], e["payload"]["per_agent_identity"]) for e in ledger.read_all() if e["payload"].get("tool") == "bridge_identity_config"]
    assert states == [("DISABLED", False), ("ENABLED", True), ("DENY_ALL:MISSING_VAULT", False)]
    assert str(lay.base) not in Path(ledger.path).read_text(encoding="utf-8")


# ---- app.py wiring (static) -----------------------------------------------------------------------------------------------------------------
def app_source():
    return (SERVER / "app.py").read_text(encoding="utf-8")


def test_app_wires_the_identity_admission_and_requires_it_when_enabled():
    tree = ast.parse(app_source())
    [call] = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "LocalAgentBridgeV1"]
    kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert kw["admission"] == "JARVIS_BRIDGE_IDENTITY"
    assert "JARVIS_BRIDGE_IDENTITY is not None" in kw["require_authenticated_identity"]
    src = app_source()
    assert "bridge_identity" in src and "bridge_credentials" not in src


def test_app_witnesses_the_identity_configuration():
    assert "bridge_identity_config_witness(JARVIS_SERVICE.orchestrator.ledger" in app_source()
