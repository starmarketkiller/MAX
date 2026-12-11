"""Ranking per identificatore: una richiesta su PC-OPT non deve restituire una nota ADL con piu' parole generiche in comune."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_v1 import vault_context as vc  # noqa: E402

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta


def _vault(tmp_path):
    d = tmp_path / "vault" / "04-System"
    d.mkdir(parents=True)
    (d / "ADL Supervisor Worker Boundary.md").write_text(
        "# Supervisor Worker Boundary\nrisorse memoria RAM gestione worker supervisor confini limiti " * 5, encoding="utf-8")
    (d / "PC-OPT-01 Resource Governor.md").write_text(
        "# PC-OPT-01\nUna sola attivita pesante per volta; lease sulla risorsa.", encoding="utf-8")
    (d / "Altro.md").write_text("# Altro\nnote su PC_OPT_02 ollama keep_alive scarico controllato", encoding="utf-8")
    return tmp_path


def test_identifier_in_title_wins_over_generic_terms(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(_vault(tmp_path)))
    pack = vc.build_context_pack("gestione risorse memoria RAM secondo PC-OPT-01", top_k=3, principal=ADM)
    assert pack["namespace"] == "SYSTEM"
    assert pack["notes"][0]["title"].startswith("PC-OPT-01")


def test_dash_and_underscore_identifiers_are_equivalent(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(_vault(tmp_path)))
    pack = vc.build_context_pack("cosa dice PC-OPT-02 su ollama", top_k=3, principal=ADM)
    assert pack["notes"][0]["title"] == "Altro"


def test_no_identifier_keeps_previous_behaviour(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(_vault(tmp_path)))
    pack = vc.build_context_pack("supervisor worker confini limiti", top_k=1, principal=ADM)
    assert pack["notes"][0]["title"].startswith("ADL")


def test_unknown_identifier_does_not_invent_a_match(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(_vault(tmp_path)))
    pack = vc.build_context_pack("ZZ-QQ-99", top_k=3, principal=ADM)
    assert pack == {"namespace": None, "notes": []}
