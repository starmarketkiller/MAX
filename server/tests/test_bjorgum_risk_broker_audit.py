"""Gate rischio/broker ammesso solo dopo il pass staged BJORGUM."""
import sys

sys.path.insert(0, "server")
from research_scripts import bjorgum_risk_broker_audit as risk


def test_candidate_and_risk_levels_are_frozen():
    assert risk.SIGNAL_NAME == "key_level_breakout"
    assert risk.MANAGEMENT_NAME == "tight_static"
    assert risk.RISK_LEVELS == (1.0, 2.0, 3.0, 4.0, 5.0)
    assert risk.MAX_ACTUAL_TRADE_RISK_PCT == 5.0


def test_research_contract_preserves_requested_leverage():
    spec = risk.research_spec(0.001)
    assert spec.leverage == 500.0
    assert spec.volume_min == 0.001
    assert spec.volume_step == 0.001


def test_safety_failure_reports_contract_coverage():
    row = {
        "broker_aware_min_0001": {
            "windows": {
                "train": {"max_dd_pct": 10.0},
                "test": {"max_dd_pct": 10.0},
            },
            "stress": {"profit_factor": 1.2},
            "test_trade_coverage_pct": 99.9,
        },
        "monte_carlo": {
            "p_lose_half_account_pct": 1.0,
            "median_max_dd_pct": 20.0,
        },
    }
    assert risk.safety_failures(row) == ["broker_trade_coverage"]
