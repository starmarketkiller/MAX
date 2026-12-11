"""Round P - contratto di DELEGA AUTENTICATA per le identita' di servizio (fixture isolate, nessuna attivazione produttiva).
Positivi: emissione da sessione dell'owner, ammissione con il solo segreto, legame a missione/tentativo/claim, fonti sottoinsieme, lettura reale dal Vault con
provenienza. Negativi: nessuna delega, etichette/ambiente/identita' dichiarata, emissione da non-owner o da claim, scadenza, revoca, claim rilasciato o
sostituito, nuovo tentativo, fonte non delegata, store corrotto o assente, segreto mai in chiaro nel file. Concorrenti: due processi emettono/revocano sullo stesso
store senza perdere record."""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from admission_helper import owner_admission  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1 import service_delegation as sd  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]
BODY = "---\nversion: 1\nepistemic: HYPOTHESIS\n---\n# PC-OPT-01\nlease risorse ollama governor\n"


def _session(user=None, *, box=None, ttl=600):
    state = box if box is not None else {}
    state.setdefault("claims", {"sub": user or pa.configured_owner_user(), "jti": "J-" + (user or "owner"), "exp": time.time() + ttl})

    def decode(token):
        if state.get("revoked"):
            raise ValueError("revocata")
        return dict(state["claims"])
    return pa.admit_from_session("jwt", decode, kinds=["vault"])


@pytest.fixture
def store(tmp_path):
    return sd.DelegationStore(tmp_path / "delegations.json")


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    d = root / "vault" / "04-System"
    d.mkdir(parents=True)
    note = d / "PC-OPT-01 Resource Governor.md"
    note.write_text(BODY, encoding="utf-8")
    monkeypatch.setattr(vc, "ROOT", root)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    return type("W", (), dict(root=root, note=note, tmp=tmp_path))


def _denied(fn, reason=None):
    with pytest.raises(pa.AdmissionDenied) as e:
        fn()
    if reason is not None:
        assert e.value.reason == reason, e.value.reason
    return e.value


# ============================================================================ positivi
def test_owner_session_issues_and_the_service_is_admitted_with_only_the_secret(store, world):
    owner = _session()
    iss = sd.issue(store, owner, service_id="jarvis-svc", kinds=["vault"], ttl_s=300)
    assert iss.secret not in repr(iss) and iss.secret not in str(owner)
    p = sd.admit_from_delegation(store, iss.secret, kinds=["vault"])
    assert p.policy_class == "service_delegate" and p.subject == "service:jarvis-svc" and p.proof_kind == sd.PROOF_SERVICE_DELEGATION
    assert p.service_id == "jarvis-svc" and p.delegation_id == iss.delegation_id and p.issued_by == owner.subject
    d = p.describe()
    assert d["service_id"] == "jarvis-svc" and d["issued_by"] == owner.subject and iss.secret not in json.dumps(d)
    got = vc.read_source(world.note, p)                          # lettura REALE dal Vault con la provenienza del servizio
    assert got["admission"]["proof_kind"] == sd.PROOF_SERVICE_DELEGATION and got["admission"]["service_id"] == "jarvis-svc"
    assert got["subject"] == "service:jarvis-svc"


def test_secret_is_never_stored_in_clear_only_its_sha256(store):
    iss = sd.issue(store, _session(), service_id="svc-a", kinds=["vault"], ttl_s=60)
    raw = store.path.read_text(encoding="utf-8")
    assert iss.secret not in raw and sd._sha(iss.secret) in raw


def test_task_bound_delegation_binds_mission_attempt_and_claim(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-b", kinds=["vault"], ttl_s=3000, queue=q, task_id=tid, claim_token=tok)
    rec = next(iter(store.load().values()))
    assert rec["task_id"] == tid and rec["attempt"] == int(q.get(tid).get("dispatch_attempts") or 0)
    assert tok not in json.dumps(rec) and rec["claim_fp"] == pa._fingerprint(tok)          # solo l'impronta del claim
    p = sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"])
    assert p.task_id == tid and p.describe()["claim_fingerprint"] == pa._fingerprint(tok)
    assert p.valid_until <= rec["expires_at"] + 1e-6


def test_requested_sources_must_be_a_subset_of_the_delegated_ones(store):
    iss = sd.issue(store, _session(), service_id="svc-c", kinds=["vault", "skills"], ttl_s=60)
    sd.admit_from_delegation(store, iss.secret, kinds=["vault"])
    sd.admit_from_delegation(store, iss.secret, kinds=["vault", "skills"])
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["legacy_index"]), "SOURCE_NOT_DELEGATED")
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["vault", "legacy_index"]), "SOURCE_NOT_DELEGATED")


def test_delegated_alternative_path_is_admitted_only_for_that_path(store, tmp_path):
    alt = tmp_path / "fallback" / "index.md"
    iss = sd.issue(store, _session(), service_id="svc-d", kinds=["vault"], alternative_paths=[alt], ttl_s=60)
    sd.admit_from_delegation(store, iss.secret, alternative_paths=[alt])
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, alternative_paths=[tmp_path / "altro.md"]), "SOURCE_NOT_DELEGATED")


def test_a_source_outside_the_delegation_is_denied_at_read_time(store, world):
    iss = sd.issue(store, _session(), service_id="svc-e", kinds=["skills"], ttl_s=60)
    p = sd.admit_from_delegation(store, iss.secret, kinds=["skills"])
    with pytest.raises(vc.SourceDenied):                                  # il Vault non e' fra le fonti delegate
        vc.read_source(world.note, p)


# ============================================================================ negativi: nessuna prova, etichette, ambiente
@pytest.mark.parametrize("bad", [None, "", 0, b"x", ["s"]])
def test_missing_or_non_string_secret_is_denied(store, bad):
    sd.issue(store, _session(), service_id="svc-f", kinds=["vault"], ttl_s=60)
    _denied(lambda: sd.admit_from_delegation(store, bad, kinds=["vault"]), "DELEGATION_SECRET_REQUIRED")


def test_unknown_secret_and_service_id_are_not_a_proof(store):
    sd.issue(store, _session(), service_id="svc-g", kinds=["vault"], ttl_s=60)
    _denied(lambda: sd.admit_from_delegation(store, "segreto-sbagliato", kinds=["vault"]), "DELEGATION_INVALID")
    _denied(lambda: sd.admit_from_delegation(store, "svc-g", kinds=["vault"]), "DELEGATION_INVALID")            # il nome del servizio non e' un segreto


def test_environment_variables_cannot_declare_a_service_identity(store, monkeypatch):
    sd.issue(store, _session(), service_id="svc-h", kinds=["vault"], ttl_s=60)
    for k, v in (("NEXUS_SERVICE_ID", "svc-h"), ("NEXUS_CALLER_ID", "svc-h"), ("NEXUS_PRINCIPAL", "owner"), ("JARVIS_SERVICE", "svc-h")):
        monkeypatch.setenv(k, v)
    _denied(lambda: sd.admit_from_delegation(store, "svc-h", kinds=["vault"]), "DELEGATION_INVALID")
    monkeypatch.delenv(sd.STORE_ENV, raising=False)
    _denied(lambda: sd.DelegationStore.from_environment(), "DELEGATION_STORE_NOT_CONFIGURED")


def test_the_caller_cannot_choose_the_service_identity_at_admission(store):
    iss = sd.issue(store, _session(), service_id="svc-i", kinds=["vault"], ttl_s=60)
    with pytest.raises(TypeError):
        sd.admit_from_delegation(store, iss.secret, kinds=["vault"], service_id="owner")
    assert sd.admit_from_delegation(store, iss.secret, kinds=["vault"]).service_id == "svc-i"


def test_the_service_principal_cannot_be_built_from_outside(store):
    with pytest.raises(TypeError):
        pa.AdmittedPrincipal(subject_id="x", subject="service:x", policy_class="service_delegate", tenant_id="t", proof_kind="X", proof_id="p",
                             task_id=None, valid_until=time.time() + 60, requested_kinds=frozenset({"vault"}), alternative_paths=frozenset(),
                             _verify=lambda t: None)


# ============================================================================ negativi: emissione
def test_a_normal_user_session_cannot_issue(store):
    _denied(lambda: sd.issue(store, _session("mario"), service_id="svc-j", kinds=["vault"], ttl_s=60), "ISSUER_MUST_BE_THE_AUTHENTICATED_OWNER_SESSION")


def test_a_claim_admission_cannot_issue_or_revoke(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    _denied(lambda: sd.issue(store, p0, service_id="svc-k", kinds=["vault"], ttl_s=60), "ISSUER_MUST_BE_THE_AUTHENTICATED_OWNER_SESSION")
    iss = sd.issue(store, _session(), service_id="svc-k", kinds=["vault"], ttl_s=60)
    _denied(lambda: sd.revoke(store, p0, iss.delegation_id), "ISSUER_MUST_BE_THE_AUTHENTICATED_OWNER_SESSION")
    sd.admit_from_delegation(store, iss.secret, kinds=["vault"])                         # la delega e' ancora valida


@pytest.mark.parametrize("bad", [None, "owner", "admin", {"policy_class": "owner"}, object()])
def test_a_declared_issuer_is_not_authenticated(store, bad):
    _denied(lambda: sd.issue(store, bad, service_id="svc-l", kinds=["vault"], ttl_s=60), "ISSUER_NOT_AUTHENTICATED")


def test_a_revoked_or_expired_owner_session_cannot_issue(store):
    box = {}
    owner = _session(box=box)
    box["revoked"] = True
    _denied(lambda: sd.issue(store, owner, service_id="svc-m", kinds=["vault"], ttl_s=60))
    assert store.load() == {}
    short = _session(ttl=60)
    _denied(lambda: sd.issue(store, short, service_id="svc-m", kinds=["vault"], ttl_s=60, now=time.time() + 3600))


@pytest.mark.parametrize("sid", ["", "A", "Owner", "svc id", "x" * 70, "../x", None, 5, "-a"])
def test_service_id_must_be_a_well_formed_name(store, sid):
    _denied(lambda: sd.issue(store, _session(), service_id=sid, kinds=["vault"], ttl_s=60), "SERVICE_ID_INVALID")


@pytest.mark.parametrize("ttl", [0, -1, sd.MAX_TTL_S + 1, None, "60", True, float("nan")])
def test_ttl_must_be_positive_and_bounded(store, ttl):
    _denied(lambda: sd.issue(store, _session(), service_id="svc-n", kinds=["vault"], ttl_s=ttl), "TTL_INVALID_OR_TOO_LONG")


def test_a_delegation_without_any_source_is_refused(store):
    _denied(lambda: sd.issue(store, _session(), service_id="svc-o", kinds=[], ttl_s=60), "NO_SOURCE_REQUESTED")
    _denied(lambda: sd.issue(store, _session(), service_id="svc-o", kinds="vault", ttl_s=60), "SOURCES_MUST_BE_A_COLLECTION")


def test_task_binding_requires_a_valid_claim(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    _denied(lambda: sd.issue(store, _session(), service_id="svc-p", kinds=["vault"], ttl_s=60, queue=q, task_id=tid, claim_token="falso"))
    _denied(lambda: sd.issue(store, _session(), service_id="svc-p", kinds=["vault"], ttl_s=60, queue=q, task_id=tid, claim_token=""), "CLAIM_TOKEN_REQUIRED")
    _denied(lambda: sd.issue(store, _session(), service_id="svc-p", kinds=["vault"], ttl_s=60, task_id=tid, claim_token=tok), "TASK_AND_QUEUE_REQUIRED_FOR_TASK_BOUND_DELEGATION")
    assert store.load() == {}


# ============================================================================ scadenza, revoca, claim
def test_expiry_is_enforced_at_admission_and_at_every_use(store):
    iss = sd.issue(store, _session(), service_id="svc-q", kinds=["vault"], ttl_s=100)
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["vault"], now=time.time() + 101), "DELEGATION_EXPIRED")
    p = sd.admit_from_delegation(store, iss.secret, kinds=["vault"])
    p.check(full=True)
    _denied(lambda: p.check(full=True, now=time.time() + 101), "ADMISSION_EXPIRED")


def test_revocation_takes_effect_on_the_next_use_of_an_already_admitted_principal(store, world):
    owner = _session()
    iss = sd.issue(store, owner, service_id="svc-r", kinds=["vault"], ttl_s=300)
    p = sd.admit_from_delegation(store, iss.secret, kinds=["vault"])
    vc.read_source(world.note, p)
    assert sd.revoke(store, owner, iss.delegation_id) is True
    _denied(lambda: p.check(full=True), None)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, p)
    assert "REVOKED" in e.value.reason
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["vault"]), "DELEGATION_REVOKED")
    assert sd.revoke(store, owner, "inesistente") is False


def test_a_released_claim_ends_a_task_bound_delegation(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-s", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    p = sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"])
    q.release_claim(tid, tok)
    _denied(lambda: p.check(full=True))
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"]))


def test_a_new_attempt_with_a_new_claim_does_not_inherit_the_delegation(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-t", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    q.release_claim(tid, tok)
    rec = q.claim_next("altro-esecutore", lease_seconds=900)
    assert rec is not None and rec["dispatch_claim"]["token"] != tok
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"]), "CLAIM_NO_LONGER_HELD")


def _edit_task(q, tid, fn):
    with q._lock:
        data = q._load()
        fn(data[tid])
        q._save(data)


def test_a_claim_whose_lease_was_shortened_after_issuance_ends_the_delegation(tmp_path, store):
    """Sopravvissuto del primo giro (D-10): la scadenza del claim e' ricontrollata a ogni uso, non solo cappata all'emissione."""
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-aa", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    p = sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"])
    _edit_task(q, tid, lambda t: t["dispatch_claim"].__setitem__("lease_expires_at", "2000-01-01T00:00:00+00:00"))
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"]), "CLAIM_EXPIRED")
    _denied(lambda: p.check(full=True), "CLAIM_EXPIRED")


def test_a_task_that_is_no_longer_active_ends_the_delegation_even_if_the_claim_object_is_still_there(tmp_path, store):
    """Sopravvissuto del primo giro (D-11): lo stato attivo del task e' verificato a ogni uso."""
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-ab", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    _edit_task(q, tid, lambda t: t.__setitem__("state", "DONE"))
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"]), "TASK_NOT_ACTIVE")


def test_the_attempt_counter_is_bound(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-u", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    recs = store.load()
    rid = next(iter(recs))
    store.mutate(lambda d: d[rid].__setitem__("attempt", int(d[rid]["attempt"]) + 7))          # il record dice un altro tentativo
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, queue=q, kinds=["vault"]), "ATTEMPT_CHANGED")


def test_task_bound_delegation_needs_the_queue_at_admission(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path)
    iss = sd.issue(store, _session(), service_id="svc-v", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["vault"]), "QUEUE_REQUIRED_FOR_TASK_BOUND_DELEGATION")


def test_the_delegation_never_outlives_the_claim_it_rests_on(tmp_path, store):
    p0, q, tid, tok = owner_admission(tmp_path, lease_seconds=120)
    iss = sd.issue(store, _session(), service_id="svc-w", kinds=["vault"], ttl_s=3000, queue=q, task_id=tid, claim_token=tok)
    assert iss.expires_at <= time.time() + 125


# ============================================================================ store: fail-closed
def test_missing_store_is_no_delegation_and_corrupt_store_is_fail_closed(store):
    _denied(lambda: sd.admit_from_delegation(store, "x", kinds=["vault"]), "DELEGATION_INVALID")
    store.path.write_text("non e' json", encoding="utf-8")
    _denied(lambda: sd.admit_from_delegation(store, "x", kinds=["vault"]), "DELEGATION_STORE_UNREADABLE")
    store.path.write_text(json.dumps({"schema": "altro", "delegations": {}}), encoding="utf-8")
    _denied(lambda: sd.admit_from_delegation(store, "x", kinds=["vault"]), "DELEGATION_STORE_MALFORMED")
    _denied(lambda: sd.issue(store, _session(), service_id="svc-x", kinds=["vault"], ttl_s=60), "DELEGATION_STORE_MALFORMED")      # non si sovrascrive un file corrotto


@pytest.mark.parametrize("patch", [{"revoked": "no"}, {"revoked": None}, {"expires_at": "domani"}, {"expires_at": True}, {"tenant_id": "altro-tenant"},
                                   {"service_id": "Owner Maiuscolo"}, {"claim_fp": "abc"}])
def test_malformed_or_tampered_records_are_denied(store, patch):
    iss = sd.issue(store, _session(), service_id="svc-y", kinds=["vault"], ttl_s=300)
    rid = next(iter(store.load()))
    store.mutate(lambda d: d[rid].update(patch))
    _denied(lambda: sd.admit_from_delegation(store, iss.secret, kinds=["vault"]))


# ============================================================================ concorrenza (processi veri)
def test_two_processes_issuing_on_the_same_store_lose_no_record(store, tmp_path):
    script = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        sys.path.insert(0, %r)
        from pathlib import Path
        from jarvis_v1 import principal_admission as pa, service_delegation as sd
        st = sd.DelegationStore(Path(%r))
        owner = pa.admit_from_session("jwt", lambda t: {"sub": pa.configured_owner_user(), "jti": "J-%s", "exp": time.time() + 600}, kinds=["vault"])
        for i in range(8):
            sd.issue(st, owner, service_id="svc-%s-%%d" %% i, kinds=["vault"], ttl_s=60)
    ''')
    procs = []
    for tag in ("a", "b"):
        src = script % (str(SERVER), str(SERVER / "tests"), str(store.path), tag, tag)
        procs.append(subprocess.Popen([sys.executable, "-I", "-c", src], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    for p in procs:
        out, err = p.communicate(timeout=180)
        assert p.returncode == 0, err[-600:]
    recs = store.load()
    assert len(recs) == 16 and len({r["service_id"] for r in recs.values()}) == 16


def test_issue_and_revoke_concurrently_keep_every_record_consistent(store, tmp_path):
    ids = [sd.issue(store, _session(), service_id="svc-%d" % i, kinds=["vault"], ttl_s=300) for i in range(6)]
    owner = _session()
    script = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from jarvis_v1 import principal_admission as pa, service_delegation as sd
        st = sd.DelegationStore(Path(%r))
        owner = pa.admit_from_session("jwt", lambda t: {"sub": pa.configured_owner_user(), "jti": "J-r", "exp": time.time() + 600}, kinds=["vault"])
        for d in %r:
            sd.revoke(st, owner, d)
    ''')
    ps = [subprocess.Popen([sys.executable, "-I", "-c", script % (str(SERVER), str(store.path), [i.delegation_id for i in ids])],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    extra = sd.issue(store, owner, service_id="svc-nuovo", kinds=["vault"], ttl_s=300)
    for p in ps:
        out, err = p.communicate(timeout=180)
        assert p.returncode == 0, err[-600:]
    recs = store.load()
    assert len(recs) == 7 and all(recs[i.delegation_id]["revoked"] is True for i in ids)
    assert recs[extra.delegation_id]["revoked"] is False
    sd.admit_from_delegation(store, extra.secret, kinds=["vault"])


def test_no_temporary_files_are_left_behind(store):
    for i in range(3):
        sd.issue(store, _session(), service_id="svc-z%d" % i, kinds=["vault"], ttl_s=60)
    left = [p.name for p in store.path.parent.iterdir() if p.name.endswith(".tmp")]
    assert left == []


# ============================================================================ BLOCKED: i percorsi senza prova restano bloccati
@pytest.mark.parametrize("bad", [None, "service:jarvis", "jarvis-svc", {"service_id": "x"}])
def test_paths_without_a_delegation_stay_blocked_and_never_fall_back_to_owner(world, bad):
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, bad)
    assert e.value.reason in ("PRINCIPAL_UNAUTHENTICATED", "PRINCIPAL_DECLARED_NOT_AUTHENTICATED")
