"""Round N F03 - autorizzazione di soggetto e fonte PRIMA dell'I/O (anche per il ripiego), confinamento sull'handle, stabilita' e identita' del
contenuto, provenienza fino al consumer. Fixture isolate in cartelle temporanee: junction e hardlink sono prove REALI (NTFS, nessun privilegio);
il symlink richiede un privilegio: se manca la prova e' dichiarata BLOCKED_ENVIRONMENT (skip esplicito), mai simulata."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis_v1 import one_request as orq  # noqa: E402
from jarvis_v1 import operational_cycle as oc  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta

BODY = "---\nversion: 3.2\nepistemic: HYPOTHESIS\n---\n# PC-OPT-01\nlease risorse ollama governor\n"
QUERY = "lease risorse ollama governor PC-OPT-01"


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    note_dir = root / "vault" / "04-System"
    note_dir.mkdir(parents=True)
    note = note_dir / "PC-OPT-01 Resource Governor.md"
    note.write_text(BODY, encoding="utf-8")
    (root / "knowledge").mkdir()
    legacy = root / "knowledge" / "knowledge_index.md"
    legacy.write_text("# indice storico\ncontenuto", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "SEGRETO-PC-OPT-01.md"
    secret.write_text("# PC-OPT-01\nlease risorse ollama governor CONTENUTO-ESTERNO-NON-AUTORIZZATO\n", encoding="utf-8")
    monkeypatch.setattr(vc, "ROOT", root)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    monkeypatch.delenv("NEXUS_KNOWLEDGE_PRINCIPAL", raising=False)     # Round O: la variabile non esiste piu'; deve restare inerte
    return type("W", (), dict(root=root, note=note, note_dir=note_dir, legacy=legacy, outside=outside, secret=secret))


def _spy_io(monkeypatch):
    """Registra ogni apertura/ammissione di una fonte: la prova che nulla e' stato toccato."""
    calls = []
    real_open, real_admit = vc._open_binary, vc._admit_identity
    monkeypatch.setattr(vc, "_open_binary", lambda p: (calls.append(("open", str(p))), real_open(p))[1])
    monkeypatch.setattr(vc, "_admit_identity", lambda p: (calls.append(("admit", str(p))), real_admit(p))[1])
    return calls


# ---------------- soggetto (Round O: identita' AUTENTICATA, non dichiarata)
@pytest.mark.parametrize("who", [None, "", "   ", "stranger", "agent:remote", "OWNER", "root", "owner", "agent:local", {"subject": "owner"}, 7])
def test_missing_or_declared_principal_is_denied_before_any_io(world, monkeypatch, who):
    """Nessuna identita' o un'etichetta dichiarata (anche `owner`): rifiutato prima di qualunque I/O. Un chiamante senza identita' NON diventa owner."""
    calls = _spy_io(monkeypatch)
    with pytest.raises(vc.SourceDenied) as e:
        vc.authorize_source(who, world.note)
    assert e.value.reason in ("PRINCIPAL_UNAUTHENTICATED", "PRINCIPAL_DECLARED_NOT_AUTHENTICATED")
    assert vc._read_admissible(world.note, who) is None and calls == []
    with pytest.raises(vc.SourceDenied):
        vc.build_context_pack(QUERY, principal=who)
    assert calls == []


def test_authenticated_principal_reads_the_source(world):
    got = vc.read_source(world.note, ADM)
    assert got["sha256"] == hashlib.sha256(world.note.read_bytes()).hexdigest() and got["principal"] == "owner"
    assert got["subject"] == ADM.subject and got["admission"]["proof_kind"] == "TASK_CLAIM" and "token" not in str(got["admission"]).lower()
    assert got["source_kind"] == "vault" and got["confined"] is True and got["stable"] is True and got["bytes"] == len(world.note.read_bytes())


def test_there_is_no_default_principal_and_the_environment_cannot_grant_one(world, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_PRINCIPAL", "owner")           # il vecchio meccanismo non ha piu' effetto
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note)
    assert e.value.reason == "PRINCIPAL_UNAUTHENTICATED"
    assert not hasattr(vc, "DEFAULT_PRINCIPAL") and not hasattr(vc, "default_principal") and not hasattr(vc, "PRINCIPAL_ENV")


def test_policy_table_is_fail_closed_for_non_owner_classes():
    assert vc.PRINCIPAL_POLICY["authenticated_user"] == frozenset()
    # Round P: si aggiunge UNA classe, `service_delegate`, raggiungibile SOLO con una delega autenticata (service_delegation): nessun'altra classe
    assert set(vc.PRINCIPAL_POLICY) == {"owner", "authenticated_user", "service_delegate"}


# ---------------- fonte: autorizzazione lessicale prima di aprire
def test_source_outside_authorized_roots_is_denied_without_touching_it(world, monkeypatch):
    calls = _spy_io(monkeypatch)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.secret, principal=ADM)
    assert e.value.reason == "SOURCE_OUTSIDE_AUTHORIZED_ROOTS" and calls == []


def test_path_traversal_is_normalized_before_the_check(world, monkeypatch):
    calls = _spy_io(monkeypatch)
    sneaky = world.note_dir / ".." / ".." / ".." / "outside" / world.secret.name
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(sneaky, principal=ADM)
    assert e.value.reason == "SOURCE_OUTSIDE_AUTHORIZED_ROOTS" and calls == []


@pytest.mark.parametrize("folder", [".obsidian", ".git", ".trash", "PROTECTED_DO_NOT_SHARE", "node_modules"])
def test_excluded_directories_are_denied_before_any_io(world, monkeypatch, folder):
    d = world.root / "vault" / folder
    d.mkdir()
    f = d / "nota.md"
    f.write_text("# riservata PC-OPT-01\n", encoding="utf-8")
    calls = _spy_io(monkeypatch)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(f, principal=ADM)
    assert e.value.reason == "SOURCE_IN_EXCLUDED_DIRECTORY" and calls == []


def test_sibling_directory_with_a_common_prefix_is_not_inside_the_root(world, monkeypatch):
    evil = world.root / "vault-extra"
    evil.mkdir()
    f = evil / "x.md"
    f.write_text("# x\n", encoding="utf-8")
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(f, principal=ADM)
    assert e.value.reason == "SOURCE_OUTSIDE_AUTHORIZED_ROOTS"


# ---------------- fonti di ripiego: stessi controlli
def test_fallback_source_is_authorized_before_reading(world, monkeypatch):
    calls = _spy_io(monkeypatch)
    k = oc._knowledge(str(world.legacy), "zzzz inesistente qqqq", "agent:remote")        # etichetta dichiarata al posto di un'ammissione
    assert k["canonical"] is False and k["excerpt"] == "" and k["denied_reason"] == "PRINCIPAL_DECLARED_NOT_AUTHENTICATED" and calls == []
    assert k["prerequisite"]
    k = oc._knowledge(str(world.legacy), "zzzz inesistente qqqq")                          # nessuna identita': niente ripiego su owner
    assert k["canonical"] is False and k["excerpt"] == "" and k["denied_reason"] == "PRINCIPAL_UNAUTHENTICATED" and calls == []


def test_fallback_outside_the_legacy_root_is_denied(world, monkeypatch):
    calls = _spy_io(monkeypatch)
    k = oc._knowledge(str(world.secret), "zzzz inesistente qqqq", principal=ADM)
    assert k["denied_reason"] == "SOURCE_OUTSIDE_AUTHORIZED_ROOTS" and k["excerpt"] == ""
    assert not [c for c in calls if world.secret.name in c[1]]                # la fonte negata non e' stata ne' ammessa ne' aperta


def test_fallback_for_the_owner_still_works_and_carries_provenance(world):
    k = oc._knowledge(str(world.legacy), "zzzz inesistente qqqq", principal=ADM)
    assert k["canonical"] is False and k["excerpt"].startswith("# indice")
    assert k["source_sha256"] == hashlib.sha256(world.legacy.read_bytes()).hexdigest()
    assert k["source_kind"] == "legacy_index" and k["principal"] == "owner" and k["source_bytes"] == len(world.legacy.read_bytes())


def test_fallback_applies_secret_redaction(world):
    world.legacy.write_text("# indice\ntoken = ABC123SEGRETO\ncontenuto\n", encoding="utf-8")
    k = oc._knowledge(str(world.legacy), "zzzz inesistente qqqq", principal=ADM)
    assert "ABC123SEGRETO" not in k["excerpt"] and "<redacted>" in k["excerpt"]


# ---------------- confinamento sull'handle
def _junction(link: Path, target: Path):
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("BLOCKED_ENVIRONMENT: junction non creabile (%s)" % r.stderr.strip()[:80])


@pytest.mark.skipif(os.name != "nt", reason="junction NTFS")
def test_junction_inside_the_vault_pointing_outside_is_never_read(world):
    _junction(world.note_dir / "jn", world.outside)
    via = world.note_dir / "jn" / world.secret.name
    assert via.exists()                                              # la junction e' reale: il percorso e' risolvibile
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(via, principal=ADM)
    assert e.value.reason in ("SOURCE_NOT_ADMISSIBLE", "SOURCE_NOT_CONFINED")
    notes = vc.search_namespace("SYSTEM", QUERY, integrity=True, principal=ADM)
    assert notes and all("ESTERNO" not in n["snippet"] and "jn" not in n["source"] for n in notes)


@pytest.mark.skipif(os.name != "nt", reason="junction NTFS")
def test_confinement_by_handle_catches_a_junction_even_if_the_path_check_is_bypassed(world, monkeypatch):
    _junction(world.note_dir / "jn", world.outside)
    monkeypatch.setattr(vc, "_admissible", lambda p: True)            # simula un controllo per percorso aggirato
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note_dir / "jn" / world.secret.name, principal=ADM)
    assert e.value.reason == "SOURCE_NOT_CONFINED"


def test_file_symlink_pointing_outside_is_never_read(world):
    link = world.note_dir / "ln.md"
    try:
        os.symlink(world.secret, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip("BLOCKED_ENVIRONMENT: symlink non creabile senza privilegio (%s)" % type(exc).__name__)
    with pytest.raises(vc.SourceDenied):
        vc.read_source(link, principal=ADM)


def test_final_path_from_the_handle_is_required_fail_closed(world, monkeypatch):
    monkeypatch.setattr(vc, "_handle_final_path", lambda fh: None)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, principal=ADM)
    assert e.value.reason == "SOURCE_NOT_CONFINED"


def test_final_path_outside_the_root_is_refused(world, monkeypatch):
    monkeypatch.setattr(vc, "_handle_final_path", lambda fh: str(world.secret))
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, principal=ADM)
    assert e.value.reason == "SOURCE_NOT_CONFINED"


def test_real_handle_final_path_matches_the_opened_file(world):
    with open(world.note, "rb") as fh:
        final = vc._handle_final_path(fh)
    assert final is not None and os.path.normcase(os.path.realpath(final)) == os.path.normcase(os.path.realpath(str(world.note)))


def test_hardlink_to_a_file_outside_the_root_is_refused(world):
    link = world.note_dir / "hl.md"
    try:
        os.link(world.secret, link)
    except OSError as exc:
        pytest.skip("BLOCKED_ENVIRONMENT: hardlink non creabile (%s)" % type(exc).__name__)
    assert link.read_text(encoding="utf-8").startswith("# PC-OPT-01")      # dal vault sembra una nota normale
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(link, principal=ADM)
    assert e.value.reason == "SOURCE_HARDLINKED"
    notes = vc.search_namespace("SYSTEM", QUERY, integrity=True, principal=ADM)
    assert all("ESTERNO" not in n["snippet"] for n in notes)


# ---------------- stabilita' e identita' del contenuto
class _Tamper:
    """Wrapper dell'handle: dopo la prima lettura la fonte viene modificata SUL POSTO (stesso inode), prima della seconda."""

    def __init__(self, fh, path, mode):
        self._fh, self._path, self._mode, self._n = fh, path, mode, 0

    def __getattr__(self, name):
        return getattr(self._fh, name)

    def __enter__(self):
        self._fh.__enter__()
        return self

    def __exit__(self, *a):
        return self._fh.__exit__(*a)

    def seek(self, *a):
        r = self._fh.seek(*a)
        if self._mode == "same_size":
            data = bytearray(Path(self._path).read_bytes())
            data[-3] = (data[-3] + 1) % 256
            with open(self._path, "r+b") as w:                      # in-place, stessa lunghezza
                w.write(bytes(data))
        elif self._mode == "grow":
            with open(self._path, "ab") as w:
                w.write(b"\nAGGIUNTO")
        return r


@pytest.mark.parametrize("mode", ["same_size", "grow"])
def test_in_place_modification_during_the_read_is_refused(world, monkeypatch, mode):
    real = vc._open_binary
    monkeypatch.setattr(vc, "_open_binary", lambda p: _Tamper(real(p), p, mode))
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, principal=ADM)
    assert e.value.reason in ("SOURCE_UNSTABLE", "SOURCE_REPLACED_DURING_READ")
    assert vc._read_admissible(world.note, principal=ADM) is None


def test_stable_content_is_identified_by_the_digest_of_the_original_bytes(world):
    got = vc.read_source(world.note, principal=ADM)
    assert got["sha256"] == hashlib.sha256(world.note.read_bytes()).hexdigest()


def test_file_replaced_between_admission_and_open_is_refused(world, monkeypatch):
    real = vc._open_binary

    def swapped(p):
        os.replace(world.secret, p)                                  # un altro file prende il posto del nome ammesso
        return real(p)
    monkeypatch.setattr(vc, "_open_binary", swapped)
    with pytest.raises(vc.SourceDenied) as e:
        vc.read_source(world.note, principal=ADM)
    assert e.value.reason in ("SOURCE_IDENTITY_CHANGED", "SOURCE_NOT_CONFINED", "SOURCE_REPLACED_DURING_READ", "SOURCE_UNSTABLE")


def test_oversized_source_is_refused_without_reading_more_than_the_limit(world):
    world.note.write_bytes(b"a" * (vc.MAX_NOTE_BYTES + 1))
    with pytest.raises(vc.SourceDenied):
        vc.read_source(world.note, principal=ADM)


# ---------------- provenienza fino al consumer
def test_provenance_reaches_the_consumer_package(world):
    k = oc._knowledge("unused", QUERY, principal=ADM)
    b = oc.knowledge_binding(k)
    assert b["knowledge_source_sha256"] == hashlib.sha256(world.note.read_bytes()).hexdigest()
    assert b["knowledge_excerpt_sha256"] == hashlib.sha256(k["excerpt"].encode("utf-8")).hexdigest() != b["knowledge_source_sha256"]
    assert b["knowledge_source_kind"] == "vault" and b["knowledge_principal"] == "owner" and b["knowledge_source_version"] == "3.2"
    pkg = oc.seal({"objective": "o", "files_allowed": ["a"], "files_forbidden": [".env"], "premium_allowed": False}, k, ("s",))
    assert pkg["body"]["knowledge_principal"] == "owner" and pkg["body"]["knowledge_source_kind"] == "vault"


def test_integrity_note_has_distinct_source_and_excerpt_digests(world):
    n = vc.search_namespace("SYSTEM", QUERY, integrity=True, principal=ADM)[0]
    assert n["sha256"] == hashlib.sha256(world.note.read_bytes()).hexdigest()
    assert n["excerpt_sha256"] == hashlib.sha256(n["snippet"].encode("utf-8")).hexdigest()
    assert n["source_bytes"] == len(world.note.read_bytes()) and n["confined"] and n["stable"] and n["principal"] == "owner"


def test_default_shape_is_unchanged_without_integrity(world):
    assert set(vc.search_namespace("SYSTEM", QUERY, principal=ADM)[0]) == {"title", "source", "snippet"}


# ---------------- one_request: soggetto ammesso prima di creare directory o leggere conoscenza
@pytest.mark.parametrize("who", [None, "agent:remote", "owner"])
def test_unauthenticated_principal_creates_nothing_and_reads_nothing(world, tmp_path, monkeypatch, who):
    seen = []
    monkeypatch.setattr(orq, "_knowledge", lambda *a, **k: seen.append(a) or {})
    ws, repo = tmp_path / "ws", tmp_path / "rp"
    out = orq.OneRequest().run("scrivi un piccolo helper", ws, repo, test_name="t.py", test_body="x", mission_id="m", next_task_id="n", principal=who)
    assert out["status"] == "REFUSED" and out["reason"].startswith("PRINCIPAL_") and out["agent_calls"] == 0 and out["prerequisite"]
    assert not ws.exists() and not repo.exists() and seen == []


def test_admission_object_is_passed_to_the_knowledge_read(world, tmp_path, monkeypatch):
    seen = []

    class Stop(Exception):
        pass

    def fake(path, objective=None, principal=None):
        seen.append((path, principal))
        raise Stop()
    monkeypatch.setattr(orq, "_knowledge", fake)
    with pytest.raises(Stop):
        orq.OneRequest().run("scrivi un piccolo helper", tmp_path / "ws", tmp_path / "rp", test_name="t.py", test_body="x", mission_id="m", next_task_id="n", principal=ADM)
    assert seen and seen[0][1] is ADM                                 # l'oggetto autenticato, non una stringa
