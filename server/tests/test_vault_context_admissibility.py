"""VEGETA 26140134cf: ammissibilita' di una fonte PRIMA della lettura, e integrita' (hash e snippet dallo stesso contenuto)."""
import hashlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_v1 import vault_context as vc  # noqa: E402

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta


def _vault(tmp_path):
    d = tmp_path / "vault" / "04-System"
    d.mkdir(parents=True)
    (d / "PC-OPT-01 Resource Governor.md").write_text("# PC-OPT-01\nlease risorse ollama governor", encoding="utf-8")
    return tmp_path, d


def _titles(pack):
    return [n["title"] for n in pack["notes"]]


def test_protected_and_hidden_folders_are_never_read_or_returned(tmp_path, monkeypatch):
    root, d = _vault(tmp_path)
    for sub in ("PROTECTED_DO_NOT_SHARE", ".obsidian", ".git", ".trash"):
        (d / sub).mkdir()
        (d / sub / ("segreto %s.md" % sub.strip(".")))  # nome distinto per sottocartella
        (d / sub / ("segreto %s.md" % sub.strip("."))).write_text("lease risorse ollama governor PC-OPT-01 contenuto riservato", encoding="utf-8")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    reads = []
    orig = Path.read_text

    def spy(self, *a, **k):
        reads.append(str(self))
        return orig(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", spy)
    pack = vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=10, principal=ADM)
    assert _titles(pack) == ["PC-OPT-01 Resource Governor"]
    assert not any(s in r for r in reads for s in ("PROTECTED_DO_NOT_SHARE", ".obsidian", ".git", ".trash")), reads


def test_oversized_note_is_skipped_without_being_read(tmp_path, monkeypatch):
    root, d = _vault(tmp_path)
    big = d / "Enorme.md"
    big.write_bytes(b"lease risorse ollama governor PC-OPT-01 " + b"x" * (vc.MAX_NOTE_BYTES + 10))
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    reads = []
    orig = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (reads.append(self.name), orig(self, *a, **k))[1])
    pack = vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=10, principal=ADM)
    assert "Enorme" not in _titles(pack) and "Enorme.md" not in reads


def test_symlink_pointing_outside_the_vault_is_not_followed(tmp_path, monkeypatch):
    root, d = _vault(tmp_path)
    outside = tmp_path / "fuori.md"
    outside.write_text("lease risorse ollama governor PC-OPT-01 file fuori dal Vault", encoding="utf-8")
    try:
        (d / "Collegamento.md").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink non creabile su questa piattaforma/permessi")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    assert "Collegamento" not in _titles(vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=10, principal=ADM))


def test_hash_and_snippet_come_from_the_same_bytes(tmp_path, monkeypatch):
    root, d = _vault(tmp_path)
    note = d / "PC-OPT-01 Resource Governor.md"
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    hit = vc.search_namespace("SYSTEM", "lease risorse ollama governor PC-OPT-01", top_k=1, integrity=True, principal=ADM)[0]
    assert hit["sha256"] == hashlib.sha256(note.read_bytes()).hexdigest()


def test_query_tool_uses_the_hash_of_the_content_it_searched_not_a_second_read(tmp_path, monkeypatch):
    import importlib.util
    root_repo = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("nkq2", root_repo / "tools" / "nexus_knowledge_query.py")
    nkq = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nkq)
    root, d = _vault(tmp_path)
    note = d / "PC-OPT-01 Resource Governor.md"
    original = hashlib.sha256(note.read_bytes()).hexdigest()
    real_search = vc.search_namespace

    def search_then_change(*a, **k):
        res = real_search(*a, **k)
        note.write_text("# PC-OPT-01\ncontenuto modificato dopo la ricerca", encoding="utf-8")   # simula una modifica tra ricerca e hash
        return res
    monkeypatch.setattr(vc, "search_namespace", search_then_change)
    out = nkq.query("lease risorse ollama governor PC-OPT-01", root=str(root), principal=ADM)
    assert out["notes"][0]["sha256"] == original, "l'hash non descrive il contenuto da cui deriva lo snippet"


def test_junction_or_link_leading_outside_the_vault_is_not_followed(tmp_path, monkeypatch):
    """Variante senza privilegi: giunzione NTFS (mklink /J) verso una cartella fuori dal Vault. Dove non e' creabile: saltato."""
    import subprocess
    root, d = _vault(tmp_path)
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "Segreto fuori.md").write_text("lease risorse ollama governor PC-OPT-01 contenuto fuori dal Vault", encoding="utf-8")
    link = d / "Giunzione"
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True, text=True)
        if r.returncode != 0:
            pytest.skip("giunzione non creabile: " + r.stderr.strip()[:80])
    else:
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("symlink non creabile")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    titles = _titles(vc.build_context_pack("lease risorse ollama governor PC-OPT-01", top_k=10, principal=ADM))
    assert "Segreto fuori" not in titles, titles
    assert "PC-OPT-01 Resource Governor" in titles
