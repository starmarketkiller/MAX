"""Round Q03 - la delega di servizio collegata ai PERCORSI REALI di ammissione (fixture isolate, nessuna attivazione produttiva).

Percorsi provati: canale diretto di `JarvisService` (unico chiamante rimasto senza ammissione), `vault_context.build_context_pack`/`read_source`, la CLI
`tools/nexus_knowledge_query.query` con un principal delegato, e (per i percorsi senza prova) il blocco fail-closed. Si verificano identita', task/tentativo/claim,
fonti (scope), scadenza, revoca e provenienza; nessun ripiego su owner; nessuna lettura prima dell'ammissione.
Il segreto della delega non e' mai in chiaro nel file ne' nelle rappresentazioni; la credenziale non si copia ne' si serializza."""
import copy
import hashlib
import json
import importlib.util
import pickle
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from admission_helper import owner_admission  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1 import service_credential as sc  # noqa: E402
from jarvis_v1 import service_delegation as sd  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402

spec = importlib.util.spec_from_file_location("nkq_q", Path(__file__).resolve().parent.parent.parent / "tools" / "nexus_knowledge_query.py")
nkq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nkq)

BODY = "---\nversion: 1\nepistemic: HYPOTHESIS\n---\n# PC-OPT-01\nlease risorse ollama governor\n"
QUERY = "lease risorse ollama governor PC-OPT-01"
CTX = "CONTESTO DI RIFERIMENTO DAL VAULT"      # compare nel prompt SOLO se la nota e' stata letta: la domanda stessa contiene gia' l'identificatore


def _owner_session(box=None):
    state = box if box is not None else {}
    state.setdefault("claims", {"sub": pa.configured_owner_user(), "jti": "J-owner", "exp": time.time() + 600})

    def decode(token):
        if state.get("revoked"):
            raise ValueError("revocata")
        return dict(state["claims"])
    return pa.admit_from_session("jwt", decode, kinds=["vault"])


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    d = root / "vault" / "04-System"
    d.mkdir(parents=True)
    note = d / "PC-OPT-01 Resource Governor.md"
    note.write_text(BODY, encoding="utf-8")
    (root / "knowledge").mkdir()
    monkeypatch.setattr(vc, "ROOT", root)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    store = sd.DelegationStore(tmp_path / "delegations.json")
    return type("W", (), dict(root=root, note=note, tmp=tmp_path, store=store))


def _service(tmp):
    from jarvis_v1.service import JarvisService
    return JarvisService(queue_path=str(tmp / "q.json"), ledger_path=str(tmp / "l.jsonl"), conversation_path=str(tmp / "c.json"))


def _capture(monkeypatch):
    """Cattura l'esito di build_context_pack (o l'eccezione) e le aperture dei file."""
    out = {"packs": [], "opens": []}
    real_pack, real_open = vc.build_context_pack, vc._open_binary

    def pack(*a, **k):
        try:
            r = real_pack(*a, **k)
        except Exception as exc:        # noqa: BLE001
            out["packs"].append(("EXC", type(exc).__name__, getattr(exc, "reason", None)))
            raise
        out["packs"].append(("OK", r))
        return r
    monkeypatch.setattr(vc, "build_context_pack", pack)
    monkeypatch.setattr(vc, "_open_binary", lambda p: (out["opens"].append(str(p)), real_open(p))[1])
    return out


def _credential(world, *, kinds=("vault",), ttl=300, **kw):
    iss = sd.issue(world.store, _owner_session(), service_id="jarvis-svc", kinds=["vault", "skills", "legacy_index"], ttl_s=ttl, **kw)
    return sc.ServiceCredential(world.store, iss.secret, kinds=kinds), iss


# ============================================================ positivi: percorso diretto di JarvisService
def test_q03_service_direct_path_reads_the_vault_with_a_delegated_principal_and_carries_provenance(world, monkeypatch):
    cred, iss = _credential(world)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    cap = _capture(monkeypatch)
    prompt = svc._build_mistral_direct_prompt(QUERY, [])
    assert CTX in prompt and "namespace=" in prompt
    assert any(str(world.note) == o for o in cap["opens"]), "la nota non e' stata letta"
    kind, pack = cap["packs"][-1]
    assert kind == "OK" and pack["notes"] and pack["notes"][0]["source"].endswith("PC-OPT-01 Resource Governor.md")
    p = svc._service_principal()
    d = p.describe()
    assert p.policy_class == "service_delegate" and d["service_id"] == "jarvis-svc" and d["proof_kind"] == sd.PROOF_SERVICE_DELEGATION
    assert iss.secret not in prompt and iss.secret not in str(d) and iss.secret not in repr(cred) and iss.secret not in str(cred)


def test_q03_each_request_gets_a_fresh_admission(world):
    cred, _ = _credential(world)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    a, b = svc._service_principal(), svc._service_principal()
    assert a is not b and a.proof_id == b.proof_id


def test_q03_cli_knowledge_query_accepts_a_delegated_principal_and_reads_only_what_is_delegated(world):
    cred, _ = _credential(world)
    out = nkq.query(QUERY, root=str(world.root), principal=cred.admit())
    assert out.get("status") is None and out["notes"] and out["notes"][0]["source"].endswith("PC-OPT-01 Resource Governor.md")


def test_q03_direct_vault_functions_accept_the_delegated_principal(world):
    cred, _ = _credential(world)
    p = cred.admit()
    pack = vc.build_context_pack(QUERY, principal=p)
    assert pack["notes"]
    got = vc.read_source(world.note, p)
    assert got["admission"]["service_id"] == "jarvis-svc" and got["subject"] == "service:jarvis-svc"


# ============================================================ negativi: percorsi senza prova restano BLOCCATI
def test_q03_without_a_credential_the_direct_path_is_blocked_and_reads_nothing(world, monkeypatch):
    svc = _service(world.tmp)
    cap = _capture(monkeypatch)
    prompt = svc._build_mistral_direct_prompt(QUERY, [])
    assert svc.last_context_block == "PRINCIPAL_UNAUTHENTICATED"
    assert CTX not in prompt and "namespace=" not in prompt
    assert cap["opens"] == [], "lettura senza ammissione"
    assert cap["packs"][-1] == ("EXC", "SourceDenied", "PRINCIPAL_UNAUTHENTICATED")


@pytest.mark.parametrize("var", ["NEXUS_SERVICE_DELEGATIONS", "NEXUS_SERVICE_DELEGATION_SECRET", "NEXUS_SERVICE_ID", "NEXUS_CLAIM_TOKEN", "NEXUS_BRIDGE_TOKEN"])
def test_q03_environment_variables_never_attach_a_credential_nor_fall_back_to_owner(world, monkeypatch, var):
    iss = sd.issue(world.store, _owner_session(), service_id="jarvis-svc", kinds=["vault"], ttl_s=300)
    monkeypatch.setenv("NEXUS_SERVICE_DELEGATIONS", str(world.store.path))
    monkeypatch.setenv(var, iss.secret if var != "NEXUS_SERVICE_DELEGATIONS" else str(world.store.path))
    monkeypatch.setenv("NEXUS_ADMIN_USER", "owner-x")
    svc = _service(world.tmp)
    cap = _capture(monkeypatch)
    prompt = svc._build_mistral_direct_prompt(QUERY, [])
    assert CTX not in prompt and cap["opens"] == []
    assert cap["packs"][-1][0] == "EXC"


def test_q03_attach_refuses_a_bare_secret_or_label(world):
    svc = _service(world.tmp)
    for bad in ("un-segreto", {"service": "jarvis"}, 7, object()):
        with pytest.raises(TypeError):
            svc.attach_service_credential(bad)
    assert svc._service_credential is None


def test_q03_a_credential_on_one_service_does_not_leak_to_another_instance(world):
    cred, _ = _credential(world)
    a, b = _service(world.tmp), _service(world.tmp)
    a.attach_service_credential(cred)
    assert a._service_principal() is not None and b._service_principal() is None


def test_q03_detaching_restores_the_blocked_state(world, monkeypatch):
    cred, _ = _credential(world)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    assert CTX in svc._build_mistral_direct_prompt(QUERY, [])
    svc.attach_service_credential(None)
    assert CTX not in svc._build_mistral_direct_prompt(QUERY, [])


# ============================================================ revoca, scadenza, scope, claim: la richiesta SUCCESSIVA e' ferma
def test_q03_revocation_stops_the_very_next_request_without_restarting_the_service(world, monkeypatch):
    cred, iss = _credential(world)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    assert CTX in svc._build_mistral_direct_prompt(QUERY, [])
    sd.revoke(world.store, _owner_session(), iss.delegation_id)
    cap = _capture(monkeypatch)
    prompt = svc._build_mistral_direct_prompt(QUERY, [])
    assert CTX not in prompt and cap["opens"] == [], "lettura dopo la revoca"


def test_q03_expiry_stops_the_next_request(world, monkeypatch):
    cred, _ = _credential(world, ttl=60)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    assert CTX in svc._build_mistral_direct_prompt(QUERY, [])
    real = time.time
    monkeypatch.setattr(sd.time, "time", lambda: real() + 3600)
    cap = _capture(monkeypatch)
    assert CTX not in svc._build_mistral_direct_prompt(QUERY, [])
    assert cap["opens"] == []


def test_q03_a_denied_delegation_gives_a_stable_reason_not_a_crash_and_never_a_secret(world, monkeypatch):
    cred, iss = _credential(world)
    sd.revoke(world.store, _owner_session(), iss.delegation_id)
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    seen = []
    real = vc.build_context_pack
    monkeypatch.setattr(vc, "build_context_pack", lambda *a, **k: (seen.append(1), real(*a, **k))[1])
    prompt = svc._build_mistral_direct_prompt(QUERY, [])          # non solleva: fail-closed
    assert iss.secret not in prompt
    assert svc.last_context_block is not None and svc.last_context_block.startswith("SERVICE_DELEGATION_DENIED:")
    assert iss.secret not in svc.last_context_block
    assert svc.last_context_block != "PRINCIPAL_UNAUTHENTICATED"      # distinguibile da «nessuna credenziale»
    with pytest.raises(pa.AdmissionDenied) as e:
        svc._service_principal()
    assert e.value.reason and iss.secret not in e.value.reason


def test_q03_scope_is_enforced_at_the_actual_read(world, monkeypatch):
    """Credenziale con SOLO `skills`: la nota del Vault non si legge e non viene nemmeno aperta."""
    cred, _ = _credential(world, kinds=("skills",))
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    cap = _capture(monkeypatch)
    prompt = svc._build_mistral_direct_prompt(QUERY, [])
    assert "PC-OPT-01 Resource Governor" not in prompt
    assert str(world.note) not in cap["opens"]


def test_q03_a_credential_asking_for_more_than_delegated_is_refused(world):
    iss = sd.issue(world.store, _owner_session(), service_id="jarvis-svc", kinds=["skills"], ttl_s=300)
    cred = sc.ServiceCredential(world.store, iss.secret, kinds=("vault",))
    with pytest.raises(pa.AdmissionDenied) as e:
        cred.admit()
    assert e.value.reason == "SOURCE_NOT_DELEGATED"


def test_q03_task_bound_delegation_follows_the_claim_through_the_service_path(world, monkeypatch):
    """Delega legata a missione/claim: finche' il claim vale il servizio legge; quando il claim e' rilasciato la richiesta successiva e' ferma."""
    p, q, tid, tok = owner_admission(world.tmp)
    owner = _owner_session()
    iss = sd.issue(world.store, owner, service_id="jarvis-svc", kinds=["vault"], ttl_s=300, queue=q, task_id=tid, claim_token=tok)
    cred = sc.ServiceCredential(world.store, iss.secret, queue=q, kinds=("vault",))
    svc = _service(world.tmp)
    svc.attach_service_credential(cred)
    assert CTX in svc._build_mistral_direct_prompt(QUERY, [])
    q.release_claim(tid, tok) if hasattr(q, "release_claim") else q.release_dispatch_claim(tid, tok)
    cap = _capture(monkeypatch)
    assert CTX not in svc._build_mistral_direct_prompt(QUERY, [])
    assert cap["opens"] == []


# ============================================================ la credenziale e' un segreto: nessuna copia, nessuna serializzazione, immutabile
def test_q03_credential_cannot_be_copied_pickled_or_changed(world):
    cred, iss = _credential(world)
    for fn in (lambda: copy.copy(cred), lambda: copy.deepcopy(cred), lambda: pickle.dumps(cred)):
        with pytest.raises(TypeError):
            fn()
    with pytest.raises(AttributeError):
        cred._secret = "altro"
    assert iss.secret not in repr(cred) and iss.secret not in str(cred)


def test_q03_constructor_validates_its_inputs(world):
    with pytest.raises(TypeError):
        sc.ServiceCredential("percorso.json", "s")
    for bad in ("", None, 5):
        with pytest.raises(ValueError):
            sc.ServiceCredential(world.store, bad)


# ============================================================ percorso reale del CICLO OPERATIVO (OperationalCycle._run)
CYCLE_NOTE = "---\nversion: 1\nepistemic: HYPOTHESIS\n---\n# Piano di continuazione\npiano di continuazione per priorita knowledge vault PC-OPT-01 lease risorse ollama governor\n"


def _run_cycle(world, name, credential, mission="NEXUS-Q03-CYCLE"):
    from jarvis_v1.operational_cycle import OperationalCycle
    base = world.tmp / name
    base.mkdir()
    (world.root / "vault" / "04-System" / "Piano di continuazione.md").write_text(CYCLE_NOTE, encoding="utf-8")
    fixture = base / "fixture.txt"
    fixture.write_text("canonical-link\n", encoding="utf-8")
    cycle = OperationalCycle(queue_path=base / "queue.json", ledger_path=base / "ledger.jsonl", checkpoint_path=base / "checkpoint.json",
                             delivery_root=base / "consegne", service_credential=credential)
    res = cycle.run({"mission_id": mission, "task_id": "TASK_" + mission.replace("-", "_"), "title": "Hash a fixture", "objective": QUERY,
                     "fixture": str(fixture), "expected_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                     "knowledge_path": str(world.root / "knowledge" / "knowledge_index.md")})
    return cycle, res


def test_q03_cycle_with_a_service_credential_reads_the_canonical_source_with_a_delegated_principal(world):
    cred, iss = _credential(world)
    cycle, res = _run_cycle(world, "ok", cred)
    assert str(res.get("knowledge_source", "")).startswith("vault:"), res.get("knowledge_source")
    assert res["knowledge_subject"] == "service:jarvis-svc" and res["knowledge_admission"]["service_id"] == "jarvis-svc"
    assert res["knowledge_source_sha256"] and iss.secret not in json.dumps(res, default=str)
    assert cycle.last_knowledge_block is None


def test_q03_cycle_without_a_credential_stays_blocked(world):
    cycle, res = _run_cycle(world, "none", None)
    assert not str(res.get("knowledge_source", "")).startswith("vault:")
    assert res.get("knowledge_subject") is None and res["knowledge_sha256"] == hashlib.sha256(b"").hexdigest()


def test_q03_cycle_after_revocation_is_blocked_with_a_stable_reason_and_no_secret(world):
    cred, iss = _credential(world)
    sd.revoke(world.store, _owner_session(), iss.delegation_id)
    cycle, res = _run_cycle(world, "revoked", cred)
    assert not str(res.get("knowledge_source", "")).startswith("vault:")
    assert cycle.last_knowledge_block and cycle.last_knowledge_block.startswith("SERVICE_DELEGATION_DENIED:")
    assert iss.secret not in cycle.last_knowledge_block and iss.secret not in json.dumps(res, default=str)


def test_q03_cycle_refuses_a_bare_secret_as_credential(world):
    from jarvis_v1.operational_cycle import OperationalCycle
    for bad in ("un-segreto", {"a": 1}, 3):
        with pytest.raises(TypeError):
            OperationalCycle(queue_path=world.tmp / "q.json", ledger_path=world.tmp / "l.jsonl", checkpoint_path=world.tmp / "c.json",
                             delivery_root=world.tmp / "d", service_credential=bad)


def test_q03_cycle_revocation_between_two_missions_applies_to_the_next_one(world):
    """Stessa istanza di ciclo: la prima missione legge, dopo la revoca la seconda e' ferma (ammissione fresca, non memorizzata)."""
    cred, iss = _credential(world)
    cycle, first = _run_cycle(world, "two", cred, mission="NEXUS-Q03-ONE")
    assert str(first.get("knowledge_source", "")).startswith("vault:")
    sd.revoke(world.store, _owner_session(), iss.delegation_id)
    fixture = world.tmp / "two" / "fixture.txt"
    second = cycle.run({"mission_id": "NEXUS-Q03-TWO", "task_id": "TASK_NEXUS_Q03_TWO", "title": "Hash a fixture", "objective": QUERY, "fixture": str(fixture),
                        "expected_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                        "knowledge_path": str(world.root / "knowledge" / "knowledge_index.md")})
    assert not str(second.get("knowledge_source", "")).startswith("vault:")
    assert cycle.last_knowledge_block and cycle.last_knowledge_block.startswith("SERVICE_DELEGATION_DENIED:")


def test_q03_cycle_principal_is_none_without_a_credential_never_a_label(world):
    from jarvis_v1.operational_cycle import OperationalCycle
    cycle = OperationalCycle(queue_path=world.tmp / "q.json", ledger_path=world.tmp / "l.jsonl", checkpoint_path=world.tmp / "c.json", delivery_root=world.tmp / "d")
    assert cycle._cycle_principal() is None and cycle.last_knowledge_block is None
