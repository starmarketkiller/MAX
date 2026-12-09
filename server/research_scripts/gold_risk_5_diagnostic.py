#!/usr/bin/env python3
"""Diagnostica esplicita GOLD a rischio 5%; non e' un gate di promozione."""
import json
import os
import random
import statistics
import sys
from dataclasses import replace

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf

OUT_PATH = "server/data_cache/gold_risk_5_diagnostic_v1.json"
START_EQUITY = 200.0
RISK_PCT = 5.0
SIMULATIONS = 5000
HORIZON_TRADES = 100
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
CANDIDATES = {
    ("TSI", "1h"): {"signal_pyramid_max_legs": 1,
                      "signal_pyramid_risk_mult": 0.5},
    ("MACD", "4h"): {"allow_flip": True},
}
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}


def trade_returns(trades):
    values = []
    for trade in trades:
        legs = trade.get("leg_risks", [])
        equity = legs[0].get("equity") if legs else None
        if equity and equity > 0:
            values.append(trade["pnl"] / equity)
    return values


def monte_carlo(returns, simulations=SIMULATIONS, horizon=HORIZON_TRADES, seed=20260805):
    if not returns:
        return None
    rng = random.Random(seed)
    finals, drawdowns = [], []
    ruined = below_start = 0
    for _ in range(simulations):
        equity = peak = START_EQUITY
        max_dd = 0.0
        hit_ruin = False
        for _ in range(horizon):
            equity *= max(0.0, 1.0 + rng.choice(returns))
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak - equity) / peak * 100.0 if peak else 100.0)
            if equity <= START_EQUITY * 0.5:
                hit_ruin = True
        finals.append(equity)
        drawdowns.append(max_dd)
        ruined += hit_ruin
        below_start += equity < START_EQUITY
    return {
        "simulations": simulations, "horizon_trades": horizon,
        "observed_return_samples": len(returns),
        "median_final_equity": round(statistics.median(finals), 2),
        "p_final_below_start_pct": round(below_start / simulations * 100.0, 1),
        "p_lose_half_account_pct": round(ruined / simulations * 100.0, 1),
        "p_max_dd_over_25_pct": round(sum(x > 25 for x in drawdowns) / simulations * 100.0, 1),
        "p_max_dd_over_40_pct": round(sum(x > 40 for x in drawdowns) / simulations * 100.0, 1),
        "median_max_dd_pct": round(statistics.median(drawdowns), 1),
    }


def compact(result):
    return {k: result.get(k) for k in (
        "data_source", "trades", "profit_factor", "expectancy_r", "return_pct",
        "final_equity", "max_dd_pct", "win_rate")}


def contract_sweep(trades):
    rows = []
    for volume_min in (0.01, 0.001, 0.0001):
        spec = replace(
            bf.XAUUSD_HIGH_LEVERAGE_001,
            name=f"XAUUSD 1:500 research min={volume_min}",
            volume_min=volume_min, volume_step=volume_min)
        rows.append({"volume_min": volume_min,
                     **bf.evaluate_trades(trades, spec)})
    return rows


def main():
    results = []
    for (strategy, timeframe), params in CANDIDATES.items():
        windows = {}
        raw_test = None
        for name, bar_range in RANGES.items():
            result = bt.run_backtest(
                symbol="XAUUSD", strategy=strategy, timeframe=timeframe,
                start_equity=START_EQUITY, risk_pct=RISK_PCT,
                require_real_data=True, bar_range=bar_range, **COSTS, **params)
            windows[name] = compact(result)
            if name == "test":
                raw_test = result
        stress = bt.run_backtest(
            symbol="XAUUSD", strategy=strategy, timeframe=timeframe,
            start_equity=START_EQUITY, risk_pct=RISK_PCT,
            require_real_data=True, bar_range=RANGES["test"], **STRESS, **params)
        broker = bf.evaluate_trades(
            raw_test["trade_list"], bf.XAUUSD_HIGH_LEVERAGE_001)
        contracts = contract_sweep(raw_test["trade_list"])
        mc = monte_carlo(trade_returns(raw_test["trade_list"]))
        results.append({
            "strategy": strategy, "timeframe": timeframe, "params": params,
            "risk_pct": RISK_PCT, "windows": windows, "stress": compact(stress),
            "broker": broker, "monte_carlo": mc,
            "contract_sweep": contracts,
            "verdict": "REJECT_5PCT" if (
                windows["train"]["max_dd_pct"] > 30 or
                windows["test"]["max_dd_pct"] > 30 or
                stress["profit_factor"] is None or stress["profit_factor"] < 1 or
                broker["executable_pct"] < 100 or
                mc["p_lose_half_account_pct"] > 5
            ) else "RESEARCH_PASS",
        })
    artifact = {
        "schema_version": 1, "purpose": "diagnostic only; never auto-deploy",
        "start_equity": START_EQUITY, "risk_pct": RISK_PCT,
        "leverage_assumption": 500.0, "results": results,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
