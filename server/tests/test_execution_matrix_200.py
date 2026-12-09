import importlib.util
from pathlib import Path


PATH = Path(__file__).parents[1] / "research_scripts" / "execution_matrix_200.py"
SPEC = importlib.util.spec_from_file_location("execution_matrix_200", PATH)
matrix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(matrix)


def result(trades=30, pf=1.2, expectancy=0.1, dd=4.0, equity=210.0):
    return {
        "trades": trades, "profit_factor": pf, "expectancy_r": expectancy,
        "max_dd_pct": dd, "final_equity": equity,
        "return_pct": (equity / 200.0 - 1.0) * 100.0,
    }


def test_score_rejects_small_train_sample():
    assert matrix._score(result(trades=19, expectancy=9.0)) < -1e8


def test_score_rejects_negative_compounded_return():
    assert matrix._score(result(equity=190.0, expectancy=9.0)) < -1e8


def test_gate_prioritizes_survival_constraints():
    assert matrix._gate(result(dd=12.01), 7)[0] is False
    assert matrix._gate(result(equity=0.0), 7)[0] is False
    assert matrix._gate(result(), 7)[0] is True


def test_variants_keep_added_leg_risk_below_base_risk():
    assert matrix.VARIANTS["pyramid_safe"]["pyramid_risk_mult"] == 0.5
    assert matrix.RISK_PCT * 1.5 == 0.75
