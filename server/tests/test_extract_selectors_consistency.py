"""VEGETA 26140134cf: l'estrattore rifiuta corrispondenze incoerenti invece di accettarle in silenzio."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "contracts"))

import extract_selectors as ex  # noqa: E402


def _entry(sid, toggle=None):
    return {"strategy_id": sid, "source": "x:1", "kind": "k", "toggle": toggle, "toggle_default": False}


def _patched(monkeypatch, mapping):
    monkeypatch.setattr(ex, "extract", lambda: (mapping, [], []))


def test_real_sources_are_consistent():
    m = ex.selector_map()
    assert len(m) == len(set(m)) and sorted(m.values()) == list(range(1, len(m) + 1))


def test_strategy_with_two_selectors_is_rejected(monkeypatch):
    _patched(monkeypatch, {1: _entry("A"), 2: _entry("A"), 3: _entry("B")})
    with pytest.raises(ValueError, match="piu' selettori"):
        ex.selector_map()


def test_toggle_shared_by_two_strategies_is_rejected(monkeypatch):
    _patched(monkeypatch, {1: _entry("A", "InpStrat_X"), 2: _entry("B", "InpStrat_X")})
    with pytest.raises(ValueError, match="interruttore condiviso"):
        ex.toggle_map()


def test_consistent_mapping_still_accepted(monkeypatch):
    _patched(monkeypatch, {1: _entry("A", "InpStrat_A"), 2: _entry("B", "InpStrat_B")})
    assert ex.selector_map() == {"A": 1, "B": 2}
