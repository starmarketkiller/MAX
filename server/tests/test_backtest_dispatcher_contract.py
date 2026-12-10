"""VEGETA 26140134cf: il dispatcher chiama ogni strategia con (c, ind, i); nessuna firma divergente (parametri posizionali obbligatori extra)."""
import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import backtest  # noqa: E402


def test_every_registered_strategy_accepts_exactly_c_ind_i():
    bad = []
    for name, fn in backtest.STRATEGIES.items():
        params = list(inspect.signature(fn).parameters.values())
        lead = [p.name for p in params[:3]]
        required_extra = [p.name for p in params[3:]
                          if p.default is inspect.Parameter.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        if lead != ["c", "ind", "i"] or required_extra:
            bad.append((name, lead, required_extra))
    assert not bad, "firme divergenti nel dispatcher: %r" % bad


def test_every_sig_function_has_the_common_leading_parameters():
    bad = [n for n, f in vars(backtest).items()
           if n.startswith("sig_") and callable(f) and list(inspect.signature(f).parameters)[:3] != ["c", "ind", "i"]]
    assert not bad, bad


def test_a_divergent_signature_would_be_detected():
    def sig_bad(c, i, ind):   # ordine invertito
        return None
    assert list(inspect.signature(sig_bad).parameters)[:3] != ["c", "ind", "i"]
