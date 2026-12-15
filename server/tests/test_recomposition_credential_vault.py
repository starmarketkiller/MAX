"""Ricomposizione - decisione B: deposito protetto del segreto di delega, con lease per missione, capacita' e durata. ISOLATO: percorsi in tmp_path, sessione owner SINTETICA
(stesso schema dei test Round P/Q), nessun segreto reale, nessuna attivazione produttiva. La protezione a riposo e' DPAPI REALE su Windows (saltata altrove: lì il deposito non parte)."""
import ast
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))
from jarvis_v1 import credential_vault as cv  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1 import service_credential as sc  # noqa: E402
from jarvis_v1 import service_delegation as sd  # noqa: E402

SECRET = "sintetico-" + "x" * 40                  # valore di PROVA: non e' una credenziale reale
dpapi = pytest.mark.skipif(os.name != "nt", reason="DPAPI reale solo su Windows")


def _owner(box=None):
    state = box if box is not None else {}
    state.setdefault("claims", {"sub": pa.configured_owner_user(), "jti": "J-owner", "exp": time.time() + 600})

    def decode(token):
        if state.get("revoked"):
            raise ValueError("revocata")
        return dict(state["claims"])
    return pa.admit_from_session("jwt", decode, kinds=["vault"])


class FakeBackend(cv.ProtectionBackend):
    """Backend di PROVA deterministico (ROT + entropia): per i casi che DPAPI non permette di simulare. Non e' un meccanismo di sicurezza."""
    name = "fake-test-backend"

    def __init__(self):
        self.fail_unprotect = False

    def protect(self, data, entropy):
        return bytes((b + len(entropy)) % 256 for b in data)

    def unprotect(self, blob, entropy):
        if self.fail_unprotect:
            raise OSError("boom")
        return bytes((b - len(entropy)) % 256 for b in blob)


@pytest.fixture
def vault(tmp_path):
    return cv.CredentialVault(tmp_path / "vault.json", FakeBackend())


def _entry(vault, **kw):
    args = dict(service_id="jarvis-core", capabilities=["knowledge.read"], secret=SECRET, ttl_s=3600)
    args.update(kw)
    return vault.deposit(_owner(), **args)


# ------------------------------------------------------------------ percorso positivo
def test_b_deposit_lease_reveal_round_trip(vault):
    _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET


def test_b_the_secret_is_never_on_disk_in_clear_and_describe_never_shows_it(vault):
    _entry(vault)
    vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    raw = vault.path.read_text(encoding="utf-8")
    assert SECRET not in raw and base64.b64encode(SECRET.encode()).decode() not in raw
    assert SECRET not in json.dumps(vault.describe()) and "blob" not in json.dumps(vault.describe())


def test_b_lease_object_hides_the_secret_and_cannot_be_copied_or_serialized(vault):
    import copy
    import pickle
    _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    assert SECRET not in repr(lease) and SECRET not in str(lease)
    for fn in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            fn(lease)
    with pytest.raises(AttributeError):
        lease.mission_id = "M-2"


# ------------------------------------------------------------------ scope: missione, capacita', servizio
def test_b_wrong_mission_or_capability_is_refused_and_does_not_consume_a_use(vault):
    _entry(vault, capabilities=["knowledge.read", "skills.read"])
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    for mission, cap in (("M-2", "knowledge.read"), ("M-1", "skills.read")):
        with pytest.raises(cv.VaultDenied) as e:
            lease.reveal(mission_id=mission, capability=cap)
        assert e.value.reason == "SCOPE_MISMATCH"
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET      # l'unico uso e' ancora disponibile


def test_b_lease_for_a_capability_not_deposited_is_denied(vault):
    _entry(vault)
    with pytest.raises(cv.VaultDenied) as e:
        vault.lease(service_id="jarvis-core", capability="trading.execute", mission_id="M-1", ttl_s=60)
    assert e.value.reason == "NO_VALID_ENTRY_FOR_SERVICE_AND_CAPABILITY"


def test_b_lease_for_another_service_is_denied_and_never_falls_back_to_the_owner(vault):
    _entry(vault)
    for service in ("altro-servizio", "owner", pa.configured_owner_user().lower().replace("_", "-")):
        with pytest.raises(cv.VaultDenied):
            vault.lease(service_id=service, capability="knowledge.read", mission_id="M-1", ttl_s=60)


def test_b_empty_vault_denies_everything(vault):
    with pytest.raises(cv.VaultDenied) as e:
        vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    assert e.value.reason == "NO_VALID_ENTRY_FOR_SERVICE_AND_CAPABILITY"


# ------------------------------------------------------------------ durata e usi
def test_b_expired_lease_is_refused(vault):
    _entry(vault)
    t0 = time.time()
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60, now=t0)
    with pytest.raises(cv.VaultDenied) as e:
        lease.reveal(mission_id="M-1", capability="knowledge.read", now=t0 + 61)
    assert e.value.reason == "LEASE_EXPIRED"
    assert lease.reveal(mission_id="M-1", capability="knowledge.read", now=t0 + 59) == SECRET


def test_b_lease_never_outlives_the_entry(vault):
    t0 = time.time()
    vault.deposit(_owner(), service_id="jarvis-core", capabilities=["knowledge.read"], secret=SECRET, ttl_s=30, now=t0)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=300, now=t0)
    assert lease.expires_at <= t0 + 30
    with pytest.raises(cv.VaultDenied):
        lease.reveal(mission_id="M-1", capability="knowledge.read", now=t0 + 31)


def test_b_no_lease_is_granted_after_the_entry_has_expired(vault):
    t0 = time.time()
    vault.deposit(_owner(), service_id="jarvis-core", capabilities=["knowledge.read"], secret=SECRET, ttl_s=30, now=t0)
    with pytest.raises(cv.VaultDenied) as e:
        vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60, now=t0 + 31)
    assert e.value.reason == "NO_VALID_ENTRY_FOR_SERVICE_AND_CAPABILITY"


def test_b_uses_are_bounded_and_consumed_atomically(vault):
    _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60, max_uses=2)
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET
    with pytest.raises(cv.VaultDenied) as e:
        lease.reveal(mission_id="M-1", capability="knowledge.read")
    assert e.value.reason == "LEASE_USES_EXHAUSTED"


@pytest.mark.parametrize("kw", [dict(ttl_s=0), dict(ttl_s=-1), dict(ttl_s=cv.MAX_LEASE_TTL_S + 1), dict(ttl_s=True), dict(ttl_s=60, max_uses=0),
                                dict(ttl_s=60, max_uses=cv.MAX_USES + 1), dict(ttl_s=60, max_uses=True), dict(ttl_s=60, mission_id=""), dict(ttl_s=60, mission_id="../x"),
                                dict(ttl_s=60, capability="Knowledge Read"), dict(ttl_s=60, service_id="A B")])
def test_b_invalid_lease_requests_are_refused(vault, kw):
    _entry(vault)
    args = dict(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    args.update(kw)
    with pytest.raises(cv.VaultDenied):
        vault.lease(**args)


@pytest.mark.parametrize("kw", [dict(ttl_s=0), dict(ttl_s=cv.MAX_ENTRY_TTL_S + 1), dict(secret=""), dict(secret=None), dict(capabilities=[]), dict(capabilities=["BAD CAP"]),
                                dict(service_id="X Y"), dict(service_id="")])
def test_b_invalid_deposits_are_refused(vault, kw):
    with pytest.raises(cv.VaultDenied):
        _entry(vault, **kw)
    assert not vault.path.exists() or vault.describe()["entries"] == []


# ------------------------------------------------------------------ revoca
def test_b_revoking_the_entry_stops_existing_leases_immediately(vault):
    entry = _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60, max_uses=3)
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET
    assert vault.revoke(_owner(), entry) is True
    with pytest.raises(cv.VaultDenied) as e:
        lease.reveal(mission_id="M-1", capability="knowledge.read")
    assert e.value.reason in ("LEASE_REVOKED", "ENTRY_REVOKED_OR_EXPIRED")
    with pytest.raises(cv.VaultDenied):
        vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-2", ttl_s=60)


def test_b_revoking_an_unknown_entry_is_false(vault):
    assert vault.revoke(_owner(), "inesistente") is False


# ------------------------------------------------------------------ autenticazione dell'owner
def test_b_deposit_and_revoke_need_an_authenticated_owner_session(vault):
    for bad in (None, "owner", {"sub": "owner"}, object()):
        with pytest.raises(cv.VaultDenied):
            vault.deposit(bad, service_id="jarvis-core", capabilities=["knowledge.read"], secret=SECRET, ttl_s=60)
        with pytest.raises(cv.VaultDenied):
            vault.revoke(bad, "x")
    assert not vault.path.exists()


def test_b_a_revoked_or_expired_owner_session_cannot_deposit(vault):
    box = {}
    owner = _owner(box)
    box["revoked"] = True
    with pytest.raises((cv.VaultDenied, pa.AdmissionDenied)):
        vault.deposit(owner, service_id="jarvis-core", capabilities=["knowledge.read"], secret=SECRET, ttl_s=60)
    assert not vault.path.exists()


# ------------------------------------------------------------------ integrita' del deposito
def test_b_a_blob_moved_to_another_entry_does_not_decrypt(tmp_path):
    vault = cv.CredentialVault(tmp_path / "v.json", FakeBackend())
    a = _entry(vault, service_id="svc-a", secret="segreto-a-" + "a" * 20)
    b = _entry(vault, service_id="svc-bbbbbbb", secret="segreto-b-" + "b" * 20)       # entropia di lunghezza diversa
    data = json.loads(vault.path.read_text(encoding="utf-8"))
    data["entries"][a]["blob_b64"] = data["entries"][b]["blob_b64"]
    vault.path.write_text(json.dumps(data), encoding="utf-8")
    lease = vault.lease(service_id="svc-a", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    got = None
    try:
        got = lease.reveal(mission_id="M-1", capability="knowledge.read")
    except cv.VaultDenied:
        pass
    assert got != "segreto-b-" + "b" * 20


@dpapi
def test_b_dpapi_a_blob_moved_between_entries_is_refused_for_real(tmp_path):
    vault = cv.CredentialVault(tmp_path / "v.json")             # backend predefinito: DPAPI reale
    a = _entry(vault, service_id="svc-a")
    b = _entry(vault, service_id="svc-b", secret="un-altro-segreto-sintetico-" + "z" * 12)
    data = json.loads(vault.path.read_text(encoding="utf-8"))
    data["entries"][a]["blob_b64"] = data["entries"][b]["blob_b64"]
    vault.path.write_text(json.dumps(data), encoding="utf-8")
    lease = vault.lease(service_id="svc-a", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    with pytest.raises(cv.VaultDenied) as e:
        lease.reveal(mission_id="M-1", capability="knowledge.read")
    assert e.value.reason == "PROTECTION_BACKEND_REFUSED_CryptUnprotectData"      # e' DPAPI stessa a rifiutare: l'entropia lega il blob alla voce


@dpapi
def test_b_dpapi_round_trip_is_real_and_the_file_holds_no_plaintext(tmp_path):
    vault = cv.CredentialVault(tmp_path / "v.json")
    _entry(vault)
    assert SECRET not in vault.path.read_text(encoding="utf-8")
    assert vault.describe()["entries"][0]["backend"] == "windows-dpapi-current-user"
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    assert lease.reveal(mission_id="M-1", capability="knowledge.read") == SECRET


@dpapi
def test_b_dpapi_corrupted_blob_is_refused(tmp_path):
    vault = cv.CredentialVault(tmp_path / "v.json")
    entry = _entry(vault)
    data = json.loads(vault.path.read_text(encoding="utf-8"))
    data["entries"][entry]["blob_b64"] = base64.b64encode(b"non-un-blob-dpapi").decode()
    vault.path.write_text(json.dumps(data), encoding="utf-8")
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    with pytest.raises(cv.VaultDenied):
        lease.reveal(mission_id="M-1", capability="knowledge.read")


def test_b_backend_failure_is_a_denial_not_a_crash_and_not_a_fallback(vault):
    _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    vault._backend.fail_unprotect = True
    with pytest.raises(cv.VaultDenied) as e:
        lease.reveal(mission_id="M-1", capability="knowledge.read")
    assert e.value.reason == "SECRET_UNPROTECT_FAILED"


@pytest.mark.parametrize("content", ["", "[]", "null", "{non json", '{"schema":"altro","entries":{},"leases":{}}', '{"schema":"nexus-credential-vault-v1"}'])
def test_b_malformed_or_foreign_vault_file_fails_closed(tmp_path, content):
    p = tmp_path / "v.json"
    p.write_text(content, encoding="utf-8")
    v = cv.CredentialVault(p, FakeBackend())
    with pytest.raises(cv.VaultDenied):
        v.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60)
    with pytest.raises(cv.VaultDenied):
        _entry(v)                                           # non si sovrascrive un file esistente illeggibile
    assert p.read_text(encoding="utf-8") == content


def test_b_without_a_protection_backend_the_vault_does_not_start(tmp_path, monkeypatch):
    import types
    target = tmp_path / "v.json"
    monkeypatch.setattr(cv, "os", types.SimpleNamespace(name="posix"))        # solo nel namespace del modulo: pathlib e il resto non cambiano
    with pytest.raises(cv.VaultDenied) as e:
        cv.CredentialVault(target)
    assert e.value.reason == "NO_PROTECTION_BACKEND_ON_THIS_PLATFORM"
    monkeypatch.undo()
    with pytest.raises(cv.VaultDenied):
        cv.CredentialVault(target, backend=object())


# ------------------------------------------------------------------ concorrenza
CHILD = r"""
import sys, time
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + "/tests")
from jarvis_v1 import credential_vault as cv
import test_recomposition_credential_vault as t
v = cv.CredentialVault(sys.argv[2], t.FakeBackend())
lease_id = sys.argv[3]
n = 0
for _ in range(int(sys.argv[4])):
    try:
        v._reveal(lease_id, "M-1", "knowledge.read", None); n += 1
    except cv.VaultDenied:
        pass
print(n)
"""


def test_b_concurrent_processes_cannot_exceed_the_use_budget(tmp_path):
    vault = cv.CredentialVault(tmp_path / "v.json", FakeBackend())
    _entry(vault)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=120, max_uses=cv.MAX_USES)
    procs = [subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(SERVER), str(vault.path), lease.lease_id, "8"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(3)]
    total = 0
    for p in procs:
        out, err = p.communicate(timeout=180)
        assert p.returncode == 0, err[-500:]
        total += int(out.strip())
    assert total == cv.MAX_USES                                     # 24 tentativi in 3 processi: esattamente i 5 usi del budget
    assert vault.describe()["leases"][0]["uses"] == cv.MAX_USES


# ------------------------------------------------------------------ legame con la delega (collegamento isolato)
def test_b_the_revealed_secret_feeds_the_existing_service_credential_with_no_owner_fallback(tmp_path):
    """Percorso completo in isolamento: emissione (owner) -> deposito -> lease -> ServiceCredential -> ammissione. Revocata la delega, l'ammissione successiva e' negata."""
    store = sd.DelegationStore(tmp_path / "delegations.json")
    owner = _owner()
    issued = sd.issue(store, owner, service_id="jarvis-core", kinds=["vault"], ttl_s=600)
    vault = cv.CredentialVault(tmp_path / "vault.json", FakeBackend())
    vault.deposit(owner, service_id="jarvis-core", capabilities=["knowledge.read"], secret=issued.secret, ttl_s=600, delegation_id=issued.delegation_id)
    lease = vault.lease(service_id="jarvis-core", capability="knowledge.read", mission_id="M-1", ttl_s=60, max_uses=2)
    cred = sc.ServiceCredential(store, lease.reveal(mission_id="M-1", capability="knowledge.read"), kinds=["vault"])
    admitted = cred.admit()
    assert getattr(admitted, "policy_class", None) == sd.SERVICE and admitted.subject != pa.configured_owner_user()
    assert sd.revoke(store, owner, issued.delegation_id) is True
    with pytest.raises(pa.AdmissionDenied):
        sc.ServiceCredential(store, lease.reveal(mission_id="M-1", capability="knowledge.read"), kinds=["vault"]).admit()


def test_b_the_vault_is_not_wired_into_any_production_module():
    """Regola statica (come per ServiceCredential): nessun modulo di produzione importa o costruisce il deposito."""
    offenders = []
    for p in SERVER.rglob("*.py"):
        rel = p.relative_to(SERVER).parts
        if "tests" in rel or "__pycache__" in rel or p.name == "credential_vault.py":
            continue
        # Gate 02 decision (for VEGETA): ONE known consumer is allowed to name the vault, bridge_credentials.py (per-agent bridge keys).
        # The rule's purpose (no production service wires the vault) is preserved: test_nothing_in_production_imports_the_credential_bridge
        # proves that nothing imports that consumer, and an allow-list entry for any other module still fails here.
        if p.name == "bridge_credentials.py" and rel == ("jarvis_v1", "bridge_credentials.py"):
            continue
        src = p.read_text(encoding="utf-8", errors="replace")
        if "credential_vault" in src or "CredentialVault" in src:
            try:
                ast.parse(src)
            except SyntaxError:
                pass
            offenders.append(str(p.relative_to(SERVER)))
    assert offenders == [], offenders
