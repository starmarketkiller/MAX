import importlib.util
from pathlib import Path


PATH = (Path(__file__).parents[1] / "research_scripts" /
        "gold_all_strategies_5_matrix.py")
SPEC = importlib.util.spec_from_file_location("gold_all_strategies_5_matrix", PATH)
matrix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(matrix)


def result(trades=30, profit_factor=1.2, return_pct=10.0, dd=10.0):
    return {
        "executed_trades": trades,
        "profit_factor": profit_factor,
        "return_pct": return_pct,
        "max_dd_pct": dd,
        "final_equity": 200.0 * (1.0 + return_pct / 100.0),
    }


def test_score_rejects_negative_compounded_return():
    assert matrix._score(result(return_pct=-0.1)) < -1e8


def test_gate_uses_declared_drawdown_boundary():
    assert matrix._gate(result(dd=30.0), 7)[0] is True
    assert matrix._gate(result(dd=30.01), 7)[0] is False


def test_gate_rejects_small_sample_and_weak_profit_factor():
    assert matrix._gate(result(trades=6), 7)[0] is False
    assert matrix._gate(result(profit_factor=0.99), 7)[0] is False


def test_targets_do_not_depend_on_filtered_audit_summary(tmp_path, monkeypatch):
    audit = {
        "summary": {"rows": []},
        "results": {
            "RARE": {
                "1h": {"fresh_theoretical_signals": 1},
                "4h": {"fresh_theoretical_signals": 0},
            }
        },
    }
    path = tmp_path / "audit.json"
    path.write_text(__import__("json").dumps(audit), encoding="utf-8")
    monkeypatch.setattr(matrix, "AUDIT_PATH", str(path))
    assert matrix._targets() == [("RARE", "1h")]
