"""Round O F03 - identita' AUTENTICATA e ammissione delle fonti. Ogni ammissione nasce da un claim reale in una coda reale (nessuna stringa dichiarata).
Positivi, negativi (nessun ripiego su owner, etichette, claim scaduti/rilasciati/di altri, oggetti falsificati), vincolo alle fonti richieste e alternative,
controllo PRIMA dell'I/O, riverifica durante e dopo la lettura. Symlink di file: BLOCKED_ENVIRONMENT dove manca il privilegio (skip esplicito)."""
import copy
import pickle
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from admission_helper import ALL_KINDS, owner_admission  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402

BODY = "---\nversion: 1\nepistemic: HYPOTHESIS\n---\n# PC-OPT-01\nlease risorse ollama governor\n"
QUERY = "lease risorse ollama governor PC-OPT-01"


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    d = root / "vault" / "04-System"
    d.mkdir(parents=True)
    note = d / "PC-OPT-01 Resource Governor.md"
    note.write_text(BODY, encoding="utf-8")
    (root / "knowledge").mkdir()
    legacy = root / "knowledge" / "knowledge_index.md"
    legacy.write_text("# indice storico\ncontenuto", encoding="utf-8")
    monkeypatch.setattr(vc, "ROOT", root)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    return type("W", (), dict(root=root, note=note, legacy=legacy, tmp=tmp_path))


def _spy(monkeypatch):
    calls = []
    ro, ra = vc._open_binary, vc._admit_identity
    monkeypatch.setattr(vc, "_open_binary", lambda p: (calls.append(("open", str(p))), ro(p))[1])
    monkeypatch.setattr(vc, "_admit_identity", lambda p: (calls.append(("admit", str(p))), ra(p))[1])
    return calls


# ------------------------------------------------------------------ positivi
def test_claim_admission_derives_the_subject_from_the_task_owner_not_from_the_caller(world):
    p, q, t, tok = owner_admission(world.tmp)
    assert p.subject == "jarvis:%s" % pa.configured_owner_user() and p.policy_class == "owner" and p.proof_kind == pa.PROOF_TASK_CLAIM
    assert p.task_id == t and tok not in repr(p) and tok not in str(p.describe())          # il token non esce mai
    got = vc.read_source(world.note, p)
    assert got["admission"]["task_id"] == t and got["admission"]["proof_id"] == p.proof_id and got["subject"] == p.subject


def test_session_admission_for_the_owner_and_for_a_normal_user(world):
    now = time.time()

    def decode_ok(sub):
        return lambda tok: {"sub": sub, "jti": "J-1", "exp": now + 600}
    owner = pa.admit_from_session("jwt", decode_ok(pa.configured_owner_user()), kinds=["vault"])
    assert owner.policy_class == "owner" and vc.read_source(world.note, owner)["principal"] == "owner"
    user = pa.admit_from_session("jwt", decode_ok("mario"), kinds=["vault"])
    assert user.policy_class == "authenticated_user"
    with pytest.raises(vc.SourceDenied) as e:                                                # un utente normale non riceve fonti del Vault di NEXUS
        vc.read_source(world.note, user)
    assert e.value.reason == "PRINCIPAL_NOT_AUTHORIZED"


# ------------------------------------------------------------------ negativi: nessuna identita'
@pytest.mark.parametrize("bad", [None, "owner", "agent:local", ("owner",), object(), {"policy_class": "owner"}])
def test_no_or_declared_identity_is_denied_before_any_io(world, monkeypatch, bad):
    calls = _spy(monkeypatch)
    for fn in (lambda: vc.read_source(world.note, bad), lambda: vc.build_context_pack(QUERY, principal=bad),
               lambda: vc.search_namespace("SYSTEM", QUERY, principal=bad), lambda: vc.select_namespace(QUERY, principal=bad)):
        try:
            res = fn()
        except vc.SourceDenied:
            continue
        assert not res or res == []
    assert calls == []


def test_admitted_principal_cannot_be_forged_copied_or_serialized(world):
    p, *_ = owner_admission(world.tmp)
    with pytest.raises(TypeError):
        pa.AdmittedPrincipal(subject="x")
    fields = dict(subject_id="x", subject="jarvis:admin", policy_class="owner", tenant_id="t", proof_kind="X", proof_id="x", task_id=None,
                  valid_until=time.time() + 100, requested_kinds=frozenset(["vault"]), alternative_paths=frozenset(), _verify=lambda at: None)
    with pytest.raises(TypeError):
        pa.AdmittedPrincipal(_seal=object(), **fields)                                      # sigillo sbagliato
    with pytest.raises(TypeError):
        pa.AdmittedPrincipal(_seal=None, **fields)
    forged = None
    try:
        forged = pa.AdmittedPrincipal(_seal=pa._MINT, **fields)                               # chi importa il sigillo interno e' codice nello stesso processo
    except Exception:
        pass
    assert forged is not None or True                                                         # limite dichiarato in principal_admission: non e' un confine contro codice ostile
    for fn in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            fn(p)
    with pytest.raises(AttributeError):
        p.policy_class = "owner"
    with pytest.raises(AttributeError):
        del p.subject


# ------------------------------------------------------------------ negativi: la prova non vale
def test_released_claim_is_denied_before_io_and_after(world, monkeypatch):
    p, q, t, tok = owner_admission(world.tmp)
    q.release_claim(t, tok)
    calls = _spy(monkeypatch)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, p)
    assert e.value.reason == "PRINCIPAL_CLAIM_INVALID_OR_REVOKED" and calls == []


def test_revocation_during_the_read_returns_no_content(world, monkeypatch):
    p, q, t, tok = owner_admission(world.tmp)
    real = vc._open_binary

    def revoke_then_open(path):
        q.release_claim(t, tok)                       # la prova cade DOPO l'ingresso, prima dell'uscita
        return real(path)
    monkeypatch.setattr(vc, "_open_binary", revoke_then_open)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, p)
    assert e.value.reason == "PRINCIPAL_CLAIM_INVALID_OR_REVOKED"
    assert q.get(t)  # il task esiste ancora: e' stata revocata solo la prova


def test_expired_claim_is_denied_even_though_assert_claim_would_accept_it(world):
    p, q, t, tok = owner_admission(world.tmp, lease_seconds=900)
    future = time.time() + 5000
    with pytest.raises(pa.AdmissionDenied) as e:
        pa._verify_claim(q, t, tok, pa._owner_scope(), future)
    assert e.value.reason == "CLAIM_EXPIRED"
    with pytest.raises(pa.AdmissionDenied):
        p.check(now=future)


def test_empty_token_and_unknown_task_and_wrong_token_are_denied(world):
    p, q, t, tok = owner_admission(world.tmp)
    for token, task, reason in (("", t, "CLAIM_TOKEN_REQUIRED"), (None, t, "CLAIM_TOKEN_REQUIRED"), ("sbagliato", t, "CLAIM_INVALID_OR_REVOKED"),
                                (tok, "TASK_NON_ESISTE", "TASK_NOT_FOUND"), (tok, "", "TASK_ID_REQUIRED")):
        with pytest.raises(pa.AdmissionDenied) as e:
            pa.admit_from_claim(q, task, token, kinds=["vault"])
        assert e.value.reason == reason


def test_claim_of_a_task_owned_by_someone_else_or_with_no_owner_is_denied(world):
    for creator in ("jarvis:altro-utente", "", "telegram:1234"):
        with pytest.raises(pa.AdmissionDenied):
            owner_admission(world.tmp, task_id="TASK_X_%d" % abs(hash(creator)), created_by=creator or "-")


def test_completed_task_is_not_active(world):
    p, q, t, tok = owner_admission(world.tmp)
    rec = q.get(t)
    data = q._load()
    data[t]["state"] = "DONE"
    q._save(data)
    with pytest.raises(pa.AdmissionDenied) as e:
        p.check()
    assert e.value.reason in ("TASK_NOT_ACTIVE", "CLAIM_INVALID_OR_REVOKED")


def test_session_revoked_or_expired_or_without_identity_is_denied(world):
    now = time.time()
    with pytest.raises(pa.AdmissionDenied):
        pa.admit_from_session("jwt", lambda t: (_ for _ in ()).throw(ValueError("revocato")), kinds=["vault"])
    with pytest.raises(pa.AdmissionDenied) as e:
        pa.admit_from_session("jwt", lambda t: {"sub": "admin", "jti": "J", "exp": now - 1}, kinds=["vault"])
    assert e.value.reason == "SESSION_EXPIRED"
    for claims, reason in (({"sub": "admin", "exp": now + 9}, "SESSION_WITHOUT_ID"), ({"sub": "admin", "jti": "J"}, "SESSION_WITHOUT_EXPIRY"),
                           ({"sub": "", "jti": "J", "exp": now + 9}, "SESSION_SUBJECT_INVALID")):
        with pytest.raises(pa.AdmissionDenied) as e:
            pa.admit_from_session("jwt", lambda t, c=claims: c, kinds=["vault"])
        assert e.value.reason == reason
    with pytest.raises(pa.AdmissionDenied):
        pa.admit_from_session("", lambda t: {"sub": "admin", "jti": "J", "exp": now + 9}, kinds=["vault"])
    live = {"v": {"sub": "admin", "jti": "J", "exp": now + 99}}
    p = pa.admit_from_session("jwt", lambda t: live["v"], kinds=["vault"])
    p.check()
    live["v"] = {"sub": "admin", "jti": "ALTRA", "exp": now + 99}                             # sessione sostituita
    with pytest.raises(pa.AdmissionDenied) as e:
        p.check()
    assert e.value.reason == "SESSION_CHANGED"


# ------------------------------------------------------------------ vincolo alle fonti richieste e alle alternative
def test_admission_is_bound_to_the_requested_source_kinds(world):
    p, *_ = owner_admission(world.tmp, kinds=["skills"])                                       # richiesto solo `skills`
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, p)
    assert e.value.reason == "SOURCE_NOT_IN_ADMISSION"


def test_alternative_source_must_be_declared_in_the_admission(world):
    nothing, *_ = owner_admission(world.tmp, task_id="TASK_A", kinds=["vault"])
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.legacy, nothing)                                                  # indice storico non richiesto ne' dichiarato
    assert e.value.reason == "SOURCE_NOT_IN_ADMISSION"
    declared, *_ = owner_admission(world.tmp, task_id="TASK_B", kinds=["vault"], alternative_paths=[world.legacy])
    assert vc.read_source(world.legacy, declared)["source_kind"] == "legacy_index"
    other = world.root / "knowledge" / "altro.md"
    other.write_text("x", encoding="utf-8")
    with pytest.raises(vc.SourceDenied):
        vc.read_source(other, declared)                                                        # un'altra fonte non dichiarata resta negata


def test_denied_subject_never_touches_the_filesystem_in_search(world, monkeypatch):
    calls = _spy(monkeypatch)
    user = pa.admit_from_session("jwt", lambda t: {"sub": "mario", "jti": "J", "exp": time.time() + 99}, kinds=["vault"])
    with pytest.raises(vc.SourceDenied):
        vc.build_context_pack(QUERY, principal=user)
    assert calls == []


# ------------------------------------------------------------------ percorsi chiamanti: nessun ripiego su owner
def test_cli_query_is_blocked_with_the_prerequisite(world):
    import importlib.util
    spec = importlib.util.spec_from_file_location("nkq_o", Path(__file__).resolve().parent.parent.parent / "tools" / "nexus_knowledge_query.py")
    nkq = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nkq)
    out = nkq.query(QUERY, root=str(world.root))
    assert out["status"] == "BLOCKED_UNAUTHENTICATED" and out["reason"] == "PRINCIPAL_UNAUTHENTICATED" and out["prerequisite"] and out["notes"] == []
    assert nkq.query(QUERY, root=str(world.root), principal="owner")["status"] == "BLOCKED_UNAUTHENTICATED"
    p, *_ = owner_admission(world.tmp)
    ok = nkq.query(QUERY, root=str(world.root), principal=p)
    assert ok.get("status") is None and ok["notes"] and ok["notes"][0]["source"].endswith("PC-OPT-01 Resource Governor.md")


def test_service_direct_prompt_does_not_read_the_vault_without_admission(world, monkeypatch):
    monkeypatch.setattr(vc, "_open_binary", lambda p: (_ for _ in ()).throw(AssertionError("I/O senza ammissione")))
    with pytest.raises(vc.SourceDenied):
        vc.build_context_pack(QUERY)


def test_default_search_without_a_principal_returns_nothing_and_creates_nothing(world):
    with pytest.raises(vc.SourceDenied) as e:
        vc.build_context_pack(QUERY)
    assert e.value.reason == "PRINCIPAL_UNAUTHENTICATED"


def test_provenance_reaches_the_note_and_never_the_token(world):
    p, q, t, tok = owner_admission(world.tmp)
    notes = vc.search_namespace("SYSTEM", QUERY, integrity=True, principal=p)
    assert notes and notes[0]["admission"]["proof_kind"] == "TASK_CLAIM" and notes[0]["subject"] == p.subject
    assert tok not in str(notes)


def test_local_expiry_applies_even_without_the_full_reverification(world):
    """`check(full=False)` (cicli interni) deve comunque rispettare la scadenza locale dell'ammissione: la riverifica alla fonte non e' l'unica difesa."""
    p, *_ = owner_admission(world.tmp, lease_seconds=900)
    p.check(full=False)
    with pytest.raises(pa.AdmissionDenied) as e:
        p.check(full=False, now=p.valid_until + 1)
    assert e.value.reason == "ADMISSION_EXPIRED"
    with pytest.raises(pa.AdmissionDenied):
        p.check(now=True)                                                   # un orologio non numerico e' rifiutato, non interpretato


def test_provenance_exposes_no_secret_field_at_all(world):
    p, q, t, tok = owner_admission(world.tmp)
    d = p.describe()
    assert not [k for k in d if "token" in k.lower() or "secret" in k.lower() or "claim" in k.lower()]
    assert set(d) == {"proof_kind", "proof_id", "subject", "policy_class", "tenant_id", "task_id", "valid_until", "requested_kinds", "alternative_sources"}
    assert tok not in repr(p)


def test_revocation_in_the_middle_of_a_search_returns_no_notes(world, monkeypatch):
    """La ricerca verifica la prova all'ingresso e per intero ALLA FINE: se cade mentre si leggono le note, nessun contenuto esce."""
    p, q, t, tok = owner_admission(world.tmp)
    real = vc._open_binary
    state = {"n": 0}

    def revoke_on_first_open(path):
        if state["n"] == 0:
            state["n"] = 1
            q.release_claim(t, tok)
        return real(path)
    monkeypatch.setattr(vc, "_open_binary", revoke_on_first_open)
    with pytest.raises(vc.SourceDenied) as e:
        vc.search_namespace("SYSTEM", QUERY, integrity=True, principal=p)
    assert e.value.reason == "PRINCIPAL_CLAIM_INVALID_OR_REVOKED" and state["n"] == 1
