import importlib.util
from pathlib import Path


PATH = Path(__file__).parents[1] / "research_scripts" / "gold_risk_5_diagnostic.py"
SPEC = importlib.util.spec_from_file_location("gold_risk_5_diagnostic", PATH)
diag = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diag)


def test_monte_carlo_is_deterministic():
    a = diag.monte_carlo([0.10, -0.05, 0.02], simulations=100, horizon=20)
    b = diag.monte_carlo([0.10, -0.05, 0.02], simulations=100, horizon=20)
    assert a == b


def test_repeated_ten_percent_loss_has_certain_half_account_ruin():
    result = diag.monte_carlo([-0.10], simulations=50, horizon=100)
    assert result["p_lose_half_account_pct"] == 100.0
    assert result["p_max_dd_over_40_pct"] == 100.0
