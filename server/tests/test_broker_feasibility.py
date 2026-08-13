import broker_feasibility as bf


def test_rejects_rounding_up_to_minimum_lot_when_it_breaks_risk_budget():
    sized = bf.size_leg(2300.0, 3.0, 1.0, 200.0, bf.XAUUSD_RESEARCH_001)
    assert sized["executable"] is False
    assert sized["reason"] == "lotto richiesto sotto il minimo"
    assert sized["min_lot_risk_pct"] == 1.5


def test_accepts_minimum_lot_when_stop_fits_budget():
    sized = bf.size_leg(2300.0, 1.0, 1.0, 200.0, bf.XAUUSD_RESEARCH_001)
    assert sized["executable"] is True
    assert sized["lots"] == 0.01
    assert sized["actual_risk_pct"] == 0.5
    assert sized["required_margin"] == 23.0


def test_trade_summary_counts_rejection_reasons():
    trades = [{"leg_risks": [{
        "entry": 2300.0, "risk_dist": 3.0, "risk_money": 1.0, "equity": 200.0,
    }]}]
    summary = bf.evaluate_trades(trades, bf.XAUUSD_RESEARCH_001)
    assert summary["legs_checked"] == 1
    assert summary["executable_pct"] == 0.0
    assert summary["median_capital_for_0_5pct"] == 600.0
    assert summary["capital_for_all_legs_at_0_5pct"] == 600.0


def test_eurusd_eu_profile_fits_ten_pip_stop_on_200_account():
    sized = bf.size_leg(
        entry=1.10, risk_dist=0.0010, risk_money=1.0, equity=200.0,
        spec=bf.EURUSD_EU_RETAIL_001)
    assert sized["executable"] is True
    assert sized["lots"] == 0.01
    assert sized["actual_risk_pct"] == 0.5
    assert round(sized["required_margin"], 2) == 36.67


def test_eu_gold_profile_uses_twenty_to_one_leverage():
    sized = bf.size_leg(
        entry=2300.0, risk_dist=1.0, risk_money=1.0, equity=200.0,
        spec=bf.XAUUSD_EU_RETAIL_001)
    assert sized["executable"] is True
    assert sized["required_margin"] == 115.0


def test_replay_rounds_to_step_and_uses_per_leg_net_r():
    trades = [{"leg_risks": [{
        "entry": 2300.0, "risk_dist": 3.0, "risk_money": 1.0,
        "equity": 200.0, "r_net": 1.0,
    }]}]
    replay = bf.replay_trades(
        trades, bf.XAUUSD_EU_HYPOTHETICAL_0001, start_equity=200.0)
    assert replay["executed_trades"] == 1
    assert replay["final_equity"] == 200.9
    assert replay["median_trade_risk_pct"] == 0.45


def test_replay_can_force_minimum_but_respects_trade_risk_cap():
    trades = [{"leg_risks": [{
        "entry": 2300.0, "risk_dist": 120.0, "risk_money": 0.1,
        "equity": 200.0, "r_net": 1.0,
    }]}]
    replay = bf.replay_trades(
        trades, bf.XAUUSD_EU_HYPOTHETICAL_0001, start_equity=200.0,
        round_up_below_min=True, max_trade_risk_pct=5.0)
    assert replay["executed_trades"] == 0
    assert replay["risk_cap_rejected_legs"] == 1


def test_high_leverage_changes_margin_not_stop_risk():
    sized = bf.size_leg(
        entry=2500.0, risk_dist=10.0, risk_money=10.0, equity=200.0,
        spec=bf.XAUUSD_HIGH_LEVERAGE_001)
    assert sized["actual_risk_pct"] == 5.0
    assert sized["required_margin"] == 5.0
