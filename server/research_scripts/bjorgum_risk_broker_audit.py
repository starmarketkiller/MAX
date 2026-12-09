#!/usr/bin/env python3
"""Gate rischio e contratto broker del solo challenger BJORGUM sopravvissuto."""
import json
import os
import sys
from dataclasses import replace

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf
from research_scripts import bjorgum_potential_audit as audit
from research_scripts.gold_risk_5_diagnostic import compact, monte_carlo


OUT_PATH = "server/data_cache/bjorgum_risk_broker_audit_v1.json"
START_EQUITY = 200.0
RISK_LEVELS = (1.0, 2.0, 3.0, 4.0, 5.0)
RANGES = audit.RANGES
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
SIGNAL_NAME = "key_level_breakout"
MANAGEMENT_NAME = "tight_static"
MAX_ACTUAL_TRADE_RISK_PCT = 5.0
MIN_TEST_TRADES = 15

SAFETY_GATES = {
    "max_train_dd_pct": 30.0,
    "max_test_dd_pct": 25.0,
    "min_stress_profit_factor": 1.0,
    "max_mc_lose_half_pct": 5.0,
    "max_mc_median_dd_pct": 30.0,
    "min_broker_trade_coverage_pct": 100.0,
}


def research_spec(volume_min):
    return replace(
        bf.XAUUSD_HIGH_LEVERAGE_001,
        name=f"XAUUSD 1:500 research min/step={volume_min}",
        volume_min=volume_min, volume_step=volume_min,
    )


def _run(risk_pct, bar_range, costs=COSTS):
    signal_fn = audit.SIGNAL_VARIANTS[SIGNAL_NAME]
    profile = audit.MANAGEMENT_PROFILES[MANAGEMENT_NAME]
    return bt.run_backtest(
        symbol="XAUUSD", strategy=audit.STRATEGY, timeframe=audit.TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=risk_pct,
        require_real_data=True, bar_range=bar_range, entry_mode="next_open",
        signal_overrides={audit.STRATEGY: signal_fn},
        **profile["management"], **costs)


def _compact_replay(result):
    return {key: value for key, value in result.items() if key != "trade_returns"}


def safety_failures(row):
    failures = []
    broker = row["broker_aware_min_0001"]
    if broker["windows"]["train"]["max_dd_pct"] > SAFETY_GATES["max_train_dd_pct"]:
        failures.append("train_dd")
    if broker["windows"]["test"]["max_dd_pct"] > SAFETY_GATES["max_test_dd_pct"]:
        failures.append("test_dd")
    stress_pf = broker["stress"]["profit_factor"]
    if stress_pf is None or stress_pf < SAFETY_GATES["min_stress_profit_factor"]:
        failures.append("stress_profit_factor")
    if row["monte_carlo"]["p_lose_half_account_pct"] > SAFETY_GATES["max_mc_lose_half_pct"]:
        failures.append("mc_lose_half")
    if row["monte_carlo"]["median_max_dd_pct"] > SAFETY_GATES["max_mc_median_dd_pct"]:
        failures.append("mc_median_dd")
    if broker["test_trade_coverage_pct"] < SAFETY_GATES["min_broker_trade_coverage_pct"]:
        failures.append("broker_trade_coverage")
    return failures


def evaluate_level(risk_pct):
    raw_windows = {
        name: _run(risk_pct, bar_range)
        for name, bar_range in RANGES.items()
    }
    stress = _run(risk_pct, RANGES["test"], costs=STRESS)
    spec_01 = research_spec(0.01)
    spec_001 = research_spec(0.001)
    spec_0001 = research_spec(0.0001)

    replay_windows_raw = {
        name: bf.replay_trades(
            result["trade_list"], spec_001, start_equity=START_EQUITY,
            round_up_below_min=True,
            max_trade_risk_pct=MAX_ACTUAL_TRADE_RISK_PCT)
        for name, result in raw_windows.items()
    }
    replay_stress_raw = bf.replay_trades(
        stress["trade_list"], spec_001, start_equity=START_EQUITY,
        round_up_below_min=True,
        max_trade_risk_pct=MAX_ACTUAL_TRADE_RISK_PCT)
    test_trades = raw_windows["test"]["trades"]
    test_coverage = (
        replay_windows_raw["test"]["executed_trades"] / test_trades * 100.0
        if test_trades else 0.0)
    broker_aware = {
        "assumption": (
            "contract 100 oz, tick 0.01=$1/lot, leverage 1:500, "
            "min/step 0.001; force minimum only inside total 5% risk cap"),
        "windows": {
            name: _compact_replay(result)
            for name, result in replay_windows_raw.items()
        },
        "stress": _compact_replay(replay_stress_raw),
        "test_trade_coverage_pct": round(test_coverage, 1),
    }
    row = {
        "risk_pct": risk_pct,
        "abstract_windows": {
            name: compact(result) for name, result in raw_windows.items()
        },
        "abstract_stress": compact(stress),
        "broker_aware_min_0001": broker_aware,
        "monte_carlo": monte_carlo(replay_windows_raw["test"]["trade_returns"]),
        "contract_feasibility_test": {
            "min_0_01": bf.evaluate_trades(raw_windows["test"]["trade_list"], spec_01),
            "min_0_001": bf.evaluate_trades(raw_windows["test"]["trade_list"], spec_001),
            "min_0_0001": bf.evaluate_trades(raw_windows["test"]["trade_list"], spec_0001),
        },
    }
    row["safety_failures"] = safety_failures(row)
    row["sample_pass"] = replay_windows_raw["test"]["executed_trades"] >= MIN_TEST_TRADES
    row["safety_pass"] = not row["safety_failures"]
    row["verdict"] = (
        "REJECT_SAFETY" if row["safety_failures"]
        else "PROVISIONAL_INSUFFICIENT_SAMPLE" if not row["sample_pass"]
        else "RESEARCH_PASS")
    return row


def run_audit():
    staged = audit.run_audit()
    if staged.get("verdict") != "PROVISIONAL_EDGE_PASS_RISK_AND_BROKER_GATES_REQUIRED":
        raise RuntimeError("BJORGUM non autorizzata ai gate rischio/broker")
    if staged.get("selected_signal_on_train_only") != SIGNAL_NAME:
        raise RuntimeError("segnale BJORGUM selezionato e audit rischio non allineati")
    if staged.get("selected_management_on_train_only") != MANAGEMENT_NAME:
        raise RuntimeError("gestione BJORGUM selezionata e audit rischio non allineati")

    levels = [evaluate_level(risk_pct) for risk_pct in RISK_LEVELS]
    passing = [row["risk_pct"] for row in levels
               if row["safety_pass"] and row["sample_pass"]]
    return {
        "schema_version": 1,
        "purpose": "BJORGUM post-edge broker/risk gate; research only",
        "strategy": audit.STRATEGY,
        "symbol": "XAUUSD",
        "timeframe": audit.TIMEFRAME,
        "signal": SIGNAL_NAME,
        "management": MANAGEMENT_NAME,
        "start_equity_eur": START_EQUITY,
        "risk_levels_pct": list(RISK_LEVELS),
        "leverage_assumption": 500.0,
        "contract_assumption_status": "UNVERIFIED_BROKER_SPEC",
        "safety_gates": SAFETY_GATES,
        "minimum_test_trades": MIN_TEST_TRADES,
        "levels": levels,
        "highest_research_pass_risk_pct": max(passing) if passing else None,
        "five_pct_verdict": levels[-1]["verdict"],
        "deployment_status": "NOT_AUTHORIZED_PENDING_BROKER_SYMBOL_EXPORT_AND_LONGER_HISTORY",
    }


def main():
    artifact = run_audit()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
