import importlib.util
from pathlib import Path


PATH = Path(__file__).parents[1] / "research_scripts" / "gold_risk_sweep.py"
SPEC = importlib.util.spec_from_file_location("gold_risk_sweep", PATH)
sweep = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sweep)


def valid_row():
    return {
        "windows": {
            "train": {"max_dd_pct": 20.0},
            "test": {"max_dd_pct": 15.0},
        },
        "stress": {"profit_factor": 1.1},
        "monte_carlo": {
            "p_lose_half_account_pct": 2.0,
            "median_max_dd_pct": 25.0,
        },
        "broker_aware_min_001": {
            "windows": {
                "train": {"max_dd_pct": 20.0},
                "test": {"max_dd_pct": 15.0},
            },
            "stress": {"profit_factor": 1.1},
            "test_trade_coverage_pct": 100.0,
        },
    }


def test_safety_failures_accepts_row_on_all_boundaries():
    row = valid_row()
    broker = row["broker_aware_min_001"]
    broker["windows"]["train"]["max_dd_pct"] = 30.0
    broker["windows"]["test"]["max_dd_pct"] = 25.0
    broker["stress"]["profit_factor"] = 1.0
    row["monte_carlo"]["p_lose_half_account_pct"] = 5.0
    row["monte_carlo"]["median_max_dd_pct"] = 30.0
    assert sweep.safety_failures(row) == []


def test_safety_failures_reports_each_material_failure():
    row = valid_row()
    broker = row["broker_aware_min_001"]
    broker["windows"]["train"]["max_dd_pct"] = 30.1
    broker["windows"]["test"]["max_dd_pct"] = 25.1
    broker["stress"]["profit_factor"] = 0.99
    row["monte_carlo"]["p_lose_half_account_pct"] = 5.1
    row["monte_carlo"]["median_max_dd_pct"] = 30.1
    broker["test_trade_coverage_pct"] = 99.9
    assert sweep.safety_failures(row) == [
        "train_dd",
        "test_dd",
        "stress_profit_factor",
        "mc_lose_half",
        "mc_median_dd",
        "broker_trade_coverage",
    ]
