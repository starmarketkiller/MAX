"""F09 (VEGETA 24fbb850e7): l'estrattore rifiuta interruttori discordanti sullo stesso mapping (default diversi dello stesso
input in file diversi; stesso selettore e stessa strategia con interruttori diversi) senza perdere provenienza,
riferimenti secondari ne' strategie disabilitate."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "contracts"))

import extract_selectors as ex  # noqa: E402

STRAT = 'SNXSSignal NXS_Strat_A(int x){ SNXSSignal s; s.stratName = "A"; return s; }\n'


def _tree(tmp_path, monkeypatch, files):
    paths = []
    for name, text in files.items():
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        paths.append(str(p))
    monkeypatch.setattr(ex, "_mql_sources", lambda: sorted(paths))


def test_consistent_tree_has_no_conflicts_and_keeps_provenance_and_secondary_refs(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = false;\n" + STRAT +
                 "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"
                 "void g(){ bool ok = NXS_SelectorAllows(1); }\n"})
    mapping, secondary, conflicts = ex.extract()
    assert conflicts == []
    assert mapping[1]["strategy_id"] == "A" and mapping[1]["toggle"] == "InpUseStrat_A" and mapping[1]["toggle_default"] is False
    assert mapping[1]["source"].endswith(":3") or ":" in mapping[1]["source"]
    assert [s["selector_index"] for s in secondary] == [1]                       # riferimento secondario preservato


def test_same_input_declared_with_different_defaults_is_a_conflict(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = true;\n" + STRAT + "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n",
        "b.mqh": "input bool InpUseStrat_A = false;\n"})
    _m, _s, conflicts = ex.extract()
    assert any("InpUseStrat_A" in c and "default discordanti" in c for c in conflicts), conflicts
    with pytest.raises(ValueError, match="default discordanti"):
        ex.selector_map()


def test_same_input_declared_twice_with_the_same_default_is_fine(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = false;\n" + STRAT + "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n",
        "b.mqh": "bool InpUseStrat_A = false;\n"})
    assert ex.extract()[2] == []


def test_same_selector_same_strategy_with_different_toggles_is_a_conflict(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = false;\ninput bool InpUseStrat_A2 = false;\n" + STRAT +
                 "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"
                 "void g(){ if(InpUseStrat_A2 && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"})
    _m, _s, conflicts = ex.extract()
    assert any("interruttori discordanti" in c and "InpUseStrat_A2" in c for c in conflicts), conflicts
    with pytest.raises(ValueError, match="interruttori discordanti"):
        ex.selector_map()


def test_same_selector_same_strategy_with_the_same_toggle_is_fine(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = false;\n" + STRAT +
                 "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"
                 "void g(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"})
    mapping, _s, conflicts = ex.extract()
    assert conflicts == [] and mapping[1]["strategy_id"] == "A"


def test_a_guard_without_toggle_next_to_a_toggled_one_is_not_reported_as_discordant(tmp_path, monkeypatch):
    # compatibilita': una guardia senza interruttore non e' discordante con una guardia con interruttore
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = false;\n" + STRAT +
                 "void f(){ if(NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"
                 "void g(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"})
    assert ex.extract()[2] == []


def test_disabled_default_is_reported_as_read_from_code_not_forced(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, {
        "a.mqh": "input bool InpUseStrat_A = true;\n" + STRAT + "void f(){ if(InpUseStrat_A && NXS_SelectorAllows(1)) NXS_Strat_A(0); }\n"})
    assert ex.extract()[0][1]["toggle_default"] is True


def test_real_sources_still_clean():
    mapping, _s, conflicts = ex.extract()
    assert conflicts == [] and len(mapping) >= 50
