"""F06 (VEGETA 24fbb850e7): run_backtest sceglie il motore in modo ESPLICITO oppure rifiuta i posizionali ambigui.
Le firme di d8 e candidato condividono solo i primi 22 parametri; oltre, lo stesso posizionale avrebbe significati diversi."""
import inspect
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backtest as bt  # noqa: E402

CAND = list(inspect.signature(bt._run_backtest_candidate).parameters)
D8 = list(inspect.signature(bt._run_backtest_d8).parameters)
N = 0
while N < min(len(CAND), len(D8)) and CAND[N] == D8[N]:
    N += 1


@pytest.fixture
def spy(monkeypatch):
    calls = []
    monkeypatch.setattr(bt, "_run_backtest_candidate", lambda *a, **k: calls.append(("candidate", a, k)) or {"engine": "candidate"})
    monkeypatch.setattr(bt, "_run_backtest_d8", lambda *a, **k: calls.append(("d8", a, k)) or {"engine": "d8"})
    return calls


def test_common_positional_prefix_is_what_the_dispatcher_assumes():
    assert N == bt._COMMON_POSITIONAL_COUNT and N >= 3


def test_positional_arguments_within_the_common_prefix_are_accepted(spy):
    assert bt.run_backtest("XAUUSD", "H1", "ADX_RSI")["engine"] == "candidate"
    assert spy[0][1] == ("XAUUSD", "H1", "ADX_RSI")


def test_ambiguous_positional_beyond_the_common_prefix_is_rejected_without_engine(spy):
    args = ("X",) * (N + 1)
    with pytest.raises(TypeError, match="ambigu"):
        bt.run_backtest(*args)
    assert spy == []


def test_explicit_engine_allows_positionals_beyond_the_prefix(spy):
    args = ("X",) * (N + 1)
    assert bt.run_backtest(*args, engine="d8")["engine"] == "d8"
    assert bt.run_backtest(*args, engine="candidate")["engine"] == "candidate"
    assert [c[0] for c in spy] == ["d8", "candidate"] and all(c[1] == args for c in spy)


def test_engine_keyword_is_never_forwarded_to_the_engines(spy):
    bt.run_backtest(symbol="XAUUSD", engine="candidate")
    assert "engine" not in spy[0][2]


def test_unknown_engine_value_is_rejected(spy):
    with pytest.raises(ValueError, match="engine"):
        bt.run_backtest(symbol="XAUUSD", engine="altro")
    assert spy == []


def test_explicit_engine_conflicting_with_the_other_engines_kwargs_is_rejected(spy):
    d8_kw = sorted(bt._D8_ONLY_KWARGS)[0]
    cand_kw = sorted(bt._CANDIDATE_ONLY_KWARGS)[0]
    with pytest.raises(TypeError, match="engine"):
        bt.run_backtest(engine="candidate", **{d8_kw: 1})
    with pytest.raises(TypeError, match="engine"):
        bt.run_backtest(engine="d8", **{cand_kw: 1})
    assert spy == []


def test_keyword_routing_is_unchanged_for_existing_callers(spy):
    bt.run_backtest(symbol="XAUUSD", **{sorted(bt._D8_ONLY_KWARGS)[0]: 1})
    bt.run_backtest(symbol="XAUUSD", **{sorted(bt._CANDIDATE_ONLY_KWARGS)[0]: 1})
    bt.run_backtest(symbol="XAUUSD")
    assert [c[0] for c in spy] == ["d8", "candidate", "candidate"]


def test_mixing_d8_and_candidate_only_kwargs_is_still_rejected(spy):
    with pytest.raises(TypeError, match="non sono combinabili"):
        bt.run_backtest(**{sorted(bt._D8_ONLY_KWARGS)[0]: 1, sorted(bt._CANDIDATE_ONLY_KWARGS)[0]: 1})
    assert spy == []


def test_positional_beyond_prefix_plus_engine_specific_kwarg_routes_by_kwarg(spy):
    args = ("X",) * (N + 1)
    bt.run_backtest(*args, **{sorted(bt._D8_ONLY_KWARGS)[0]: 1})        # il kwarg d8-only rende il motore inequivocabile
    assert spy[0][0] == "d8"


def test_real_engines_agree_on_the_common_prefix_names():
    assert CAND[:N] == D8[:N] and CAND[N] != D8[N]
