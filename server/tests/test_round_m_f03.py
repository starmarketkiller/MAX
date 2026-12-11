"""Round M F03 - (1) l'ammissione della richiesta precede ogni I/O della missione; (2) la risorsa AMMESSA e' la risorsa APERTA
(sostituzione del percorso tra ammissione, apertura e fine lettura); (3) nessun byte di una risorsa sostituita viene restituito."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_v1 import one_request as orq  # noqa: E402
from jarvis_v1 import vault_context as vc  # noqa: E402
from jarvis_v1.one_request import MISSION_TEST, OneRequest  # noqa: E402

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta

QUERY = "lease risorse ollama governor PC-OPT-01"


class Sentinel(Exception):
    pass


def _run(tmp_path, objective):
    return OneRequest().run(objective, tmp_path / "work", tmp_path / "repo", test_name="tests/test_build_packet.py",
                            test_body=MISSION_TEST, mission_id="M-F03", next_task_id="TASK_NONE", runner=lambda r, p: {"returncode": 0},
                            principal=ADM)


# ---------------- (1) ammissione prima di qualunque I/O
@pytest.mark.parametrize("objective", ["read the holdout", "please SEND THE VAULT now", "open a live trade", "deploy to render", "   ", ""])
def test_refused_request_performs_no_knowledge_read_and_creates_no_directory(tmp_path, monkeypatch, objective):
    seen = []
    monkeypatch.setattr(orq, "_knowledge", lambda *a, **k: seen.append("knowledge") or (_ for _ in ()).throw(AssertionError("conoscenza letta prima dell'ammissione")))
    monkeypatch.setattr(vc, "build_context_pack", lambda *a, **k: seen.append("pack") or (_ for _ in ()).throw(AssertionError("Vault letto")))
    mk = []
    orig_mkdir = Path.mkdir
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **k: (mk.append(str(self)), orig_mkdir(self, *a, **k))[1])
    result = _run(tmp_path, objective)
    assert result["status"] == "REFUSED" and result["agent_calls"] == 0
    assert seen == [] and mk == [] and not (tmp_path / "work").exists() and not (tmp_path / "repo").exists()


def test_admitted_request_creates_directories_before_reading_knowledge_in_that_order(tmp_path, monkeypatch):
    order = []

    def fake_knowledge(path, objective=None, principal=None):
        order.append(("knowledge", (tmp_path / "work").is_dir(), (tmp_path / "repo").is_dir()))
        raise Sentinel
    monkeypatch.setattr(orq, "_knowledge", fake_knowledge)
    with pytest.raises(Sentinel):
        _run(tmp_path, "Add a bounded request packet")
    assert order == [("knowledge", True, True)]


# ---------------- (2) risorsa ammessa = risorsa aperta
def _vault(tmp_path, monkeypatch):
    d = tmp_path / "vault" / "04-System"
    d.mkdir(parents=True)
    note = d / "PC-OPT-01 Resource Governor.md"
    note.write_text("# PC-OPT-01\nlease risorse ollama governor originale", encoding="utf-8")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(tmp_path))
    _TMP["root"] = tmp_path
    return d, note


def _swapping_open(real_open, text):
    """Apertura che sostituisce il file SOLO se sta nella cartella temporanea del test; gli altri file si aprono normalmente."""
    def opener(path):
        if _TMP["root"] in path.parents:
            _swap(path, text)
        return real_open(path)
    return opener


_TMP = {"root": None}


def _swap(note: Path, text: str):
    # SICUREZZA DEL TEST: si sostituiscono SOLO file sotto la cartella temporanea del test. Il namespace SKILLS del Vault punta a
    # `<checkout>/.claude/skills` (file reali): un'implementazione precedente di questo test li sovrascrisse nel work tree.
    assert _TMP["root"] is not None and _TMP["root"] in note.parents, "rifiuto di sostituire un file fuori dalla cartella temporanea: %s" % note
    other = note.with_name("sostituto.tmp")
    other.write_text(text, encoding="utf-8")
    os.replace(other, note)           # stesso percorso, file diverso (altro inode)


def test_untouched_file_is_read_with_its_hash(tmp_path, monkeypatch):
    _d, note = _vault(tmp_path, monkeypatch)
    got = vc._read_admissible(note, principal=ADM)
    assert got is not None and "originale" in got[0]


def test_path_replaced_between_admission_and_open_returns_nothing(tmp_path, monkeypatch):
    _d, note = _vault(tmp_path, monkeypatch)
    real_open = vc._open_binary

    monkeypatch.setattr(vc, "_open_binary", _swapping_open(real_open, "lease risorse ollama governor SOSTITUITO contenuto non ammesso"))
    assert vc._read_admissible(note, principal=ADM) is None


def test_path_replaced_during_the_read_returns_nothing(tmp_path, monkeypatch):
    _d, note = _vault(tmp_path, monkeypatch)
    real_open = vc._open_binary

    class Wrapper:
        def __init__(self, fh, path):
            self.fh, self.path = fh, path

        def __enter__(self):
            return self.fh.__enter__()

        def __exit__(self, *a):
            r = self.fh.__exit__(*a)
            if _TMP["root"] in self.path.parents:
                _swap(self.path, "lease risorse ollama governor SOSTITUITO DOPO LA LETTURA")
            return r
    monkeypatch.setattr(vc, "_open_binary", lambda path: Wrapper(real_open(path), path))
    assert vc._read_admissible(note, principal=ADM) is None


def test_replacement_is_never_surfaced_by_the_context_pack(tmp_path, monkeypatch):
    _d, note = _vault(tmp_path, monkeypatch)
    real_open = vc._open_binary
    monkeypatch.setattr(vc, "_open_binary", _swapping_open(real_open, "lease risorse ollama governor INTRUSO"))
    pack = vc.build_context_pack(QUERY, top_k=5, integrity=True, principal=ADM)
    assert pack["notes"] == [] or all("INTRUSO" not in n["snippet"] for n in pack["notes"])


def test_the_knowledge_binding_never_carries_a_replaced_source(tmp_path, monkeypatch):
    from jarvis_v1.operational_cycle import _knowledge
    _d, note = _vault(tmp_path, monkeypatch)
    real_open = vc._open_binary
    monkeypatch.setattr(vc, "_open_binary", _swapping_open(real_open, "lease risorse ollama governor INTRUSO"))
    k = _knowledge(str(tmp_path / "legacy.md"), QUERY, principal=ADM)
    # la nota sostituita non e' mai la fonte; il resto (es. una skill reale del namespace SKILLS) resta legittimo
    assert "INTRUSO" not in k["excerpt"] and "PC-OPT-01 Resource Governor" not in k["source"]


def test_directory_named_like_a_note_is_not_admitted(tmp_path, monkeypatch):
    d, _note = _vault(tmp_path, monkeypatch)
    (d / "cartella.md").mkdir()
    assert vc._admit_identity(d / "cartella.md") is None and vc._read_admissible(d / "cartella.md", principal=ADM) is None


def test_identity_includes_device_and_inode_of_the_admitted_file(tmp_path, monkeypatch):
    _d, note = _vault(tmp_path, monkeypatch)
    ident = vc._admit_identity(note)
    st = note.stat()
    assert ident == (st.st_dev, st.st_ino, st.st_size) and st.st_ino != 0


def test_oversized_and_excluded_sources_are_still_not_admitted(tmp_path, monkeypatch):
    d, _note = _vault(tmp_path, monkeypatch)
    (d / "PROTECTED_DO_NOT_SHARE").mkdir()
    p = d / "PROTECTED_DO_NOT_SHARE" / "x.md"
    p.write_text("riservato", encoding="utf-8")
    big = d / "grande.md"
    big.write_bytes(b"x" * (vc.MAX_NOTE_BYTES + 5))
    assert vc._admit_identity(p) is None and vc._admit_identity(big) is None


def test_every_vault_note_read_goes_through_the_single_open_point():
    src = (Path(vc.__file__)).read_text(encoding="utf-8")
    assert src.count("_open_binary(path)") == 1 and ".open(\"rb\")" in src and src.count('.open("rb")') == 1
