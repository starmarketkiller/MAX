"""F03 (VEGETA 24fbb850e7): lettura limitata, digest della fonte originale distinto da quello dell'estratto,
provenienza/versione legate alla consegna, ripiego soggetto al controllo di ammissibilita'."""
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_v1 import operational_cycle as oc  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta

BODY = "---\nversion: 3.2\nepistemic: HYPOTHESIS\n---\n# PC-OPT-01\nlease risorse ollama governor " + "x" * 900 + "\n"


def _vault(tmp_path, body=BODY, name="PC-OPT-01 Resource Governor.md"):
    d = tmp_path / "vault" / "04-System"
    d.mkdir(parents=True)
    (d / name).write_text(body, encoding="utf-8")
    return tmp_path, d / name


def test_read_is_bounded_even_if_file_grows_after_the_size_check(tmp_path, monkeypatch):
    root, note = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))           # fonte autorizzata: l'autorizzazione precede l'apertura (Round N)
    monkeypatch.setattr(vc, "_admissible", lambda p: True)          # simula la crescita tra controllo e lettura
    note.write_bytes(b"a" * (vc.MAX_NOTE_BYTES * 3))
    consumed = []
    real = Path.open

    def spy(self, *a, **k):
        fh = real(self, *a, **k)
        orig = fh.read

        def read(n=-1):
            data = orig(n)
            consumed.append((n, len(data)))
            return data
        fh.read = read
        return fh
    monkeypatch.setattr(Path, "open", spy)
    assert vc._read_admissible(note, principal=ADM) is None
    assert consumed and all(n == vc.MAX_NOTE_BYTES + 1 and got <= vc.MAX_NOTE_BYTES + 1 for n, got in consumed), consumed


def test_note_exactly_at_limit_is_readable_and_one_byte_more_is_refused(tmp_path, monkeypatch):
    root, note = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    note.write_bytes(b"y" * vc.MAX_NOTE_BYTES)
    assert vc._read_admissible(note, principal=ADM) is not None
    note.write_bytes(b"y" * (vc.MAX_NOTE_BYTES + 1))
    assert vc._read_admissible(note, principal=ADM) is None


def test_source_digest_differs_from_excerpt_digest_and_matches_original_bytes(tmp_path, monkeypatch):
    root, note = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    k = oc._knowledge("unused", "lease risorse ollama governor PC-OPT-01", principal=ADM)
    assert k["canonical"] is True
    assert k["source_sha256"] == hashlib.sha256(note.read_bytes()).hexdigest()
    assert k["excerpt_sha256"] == hashlib.sha256(k["excerpt"].encode("utf-8")).hexdigest()
    assert k["source_sha256"] != k["excerpt_sha256"]
    assert k["sha256"] == k["excerpt_sha256"]                         # compatibilita' dei chiamanti esistenti
    assert k["source_version"] == "3.2" and k["epistemic"] == "HYPOTHESIS"


def test_unversioned_note_is_labelled_not_invented(tmp_path, monkeypatch):
    root, _ = _vault(tmp_path, body="# PC-OPT-01\nlease risorse ollama governor\n")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    k = oc._knowledge("unused", "lease risorse ollama governor PC-OPT-01", principal=ADM)
    assert k["source_version"] == "UNVERSIONED" and k["epistemic"] == "UNLABELLED"


def test_delivery_package_binds_source_digest_version_and_provenance(tmp_path, monkeypatch):
    root, note = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    k = oc._knowledge("unused", "lease risorse ollama governor PC-OPT-01", principal=ADM)
    pkg = oc.seal({"objective": "o", "files_allowed": ["a"], "files_forbidden": [".env"], "premium_allowed": False}, k, ("s",))
    body = pkg["body"]
    assert body["knowledge_source_sha256"] == hashlib.sha256(note.read_bytes()).hexdigest()
    assert body["knowledge_source_version"] == "3.2" and body["knowledge_source"].startswith("vault:")
    # il legame e' coperto dal digest del pacchetto: cambiare la fonte cambia lo sha256 del pacchetto
    k2 = dict(k, source_sha256="0" * 64)
    pkg2 = oc.seal({"objective": "o", "files_allowed": ["a"], "files_forbidden": [".env"], "premium_allowed": False}, k2, ("s",))
    assert pkg2["sha256"] != pkg["sha256"]


def test_knowledge_binding_fields(tmp_path, monkeypatch):
    root, _ = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    b = oc.knowledge_binding(oc._knowledge("unused", "lease risorse ollama governor PC-OPT-01", principal=ADM))
    assert {"knowledge_sha256", "knowledge_source_sha256", "knowledge_source", "knowledge_source_version"} <= set(b)       # insieme storico
    assert set(b) == {"knowledge_sha256", "knowledge_source_sha256", "knowledge_source", "knowledge_source_version",
                      "knowledge_excerpt_sha256", "knowledge_source_kind", "knowledge_principal",
                      "knowledge_subject", "knowledge_admission"}                                                       # Round N/O: provenienza e ammissione fino al consumer
    assert b["knowledge_source_kind"] == "vault" and b["knowledge_principal"] == "owner" and b["knowledge_excerpt_sha256"] == b["knowledge_sha256"]


def test_fallback_is_subject_to_admissibility_and_bounded(tmp_path, monkeypatch):
    # nessun Vault utile -> ripiego; un indice enorme non viene letto per intero e non e' ammesso
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(tmp_path / "vuoto"))
    big = vc.ROOT / "knowledge" / "_f03_big_index.md"
    (tmp_path / "knowledge").mkdir()
    idx = tmp_path / "knowledge" / "knowledge_index.md"
    idx.write_bytes(b"z" * (vc.MAX_NOTE_BYTES + 10))
    monkeypatch.setattr(vc, "ROOT", tmp_path)
    k = oc._knowledge(str(idx), "zzzz inesistente qqqq", principal=ADM)
    assert k["canonical"] is False and k["excerpt"] == "" and k["source_sha256"] is None
    assert "UNAVAILABLE" in k["source"] and k["denied_reason"] in ("SOURCE_NOT_ADMISSIBLE", "SOURCE_TOO_LARGE")   # rifiutato per la DIMENSIONE, non per il percorso


def test_fallback_small_index_still_works_with_source_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(tmp_path / "vuoto"))
    (tmp_path / "knowledge").mkdir()
    idx = tmp_path / "knowledge" / "knowledge_index.md"
    idx.write_text("# indice storico\ncontenuto", encoding="utf-8")
    monkeypatch.setattr(vc, "ROOT", tmp_path)
    k = oc._knowledge(str(idx), "zzzz inesistente qqqq", principal=ADM)
    assert k["canonical"] is False and k["excerpt"].startswith("# indice") and k["source_sha256"] == hashlib.sha256(idx.read_bytes()).hexdigest()


def test_default_search_shape_is_unchanged_without_integrity(tmp_path, monkeypatch):
    root, _ = _vault(tmp_path)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    pack = vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=1, principal=ADM)
    assert set(pack["notes"][0]) == {"title", "source", "snippet"}
    pack = vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=1, integrity=True, principal=ADM)
    assert {"sha256", "epistemic", "source_version"} <= set(pack["notes"][0])


def test_inadmissible_sources_never_reach_the_delivery(tmp_path, monkeypatch):
    root, note = _vault(tmp_path)
    prot = note.parent / "PROTECTED_DO_NOT_SHARE"
    prot.mkdir()
    (prot / "segreto.md").write_text("lease risorse ollama governor PC-OPT-01 PC-OPT-01 PC-OPT-01 riservato", encoding="utf-8")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    k = oc._knowledge("unused", "lease risorse ollama governor PC-OPT-01", principal=ADM)
    assert "segreto" not in k["source"] and "riservato" not in k["excerpt"]
