#!/usr/bin/env python3
"""Confronto di sopravvivenza GOLD tra 1% e 5% di rischio per trade.

Lo sweep non seleziona nuovi parametri di segnale: rivaluta esclusivamente il
money management dei candidati gia' sopravvissuti alla matrice out-of-sample.
L'artefatto e' di ricerca e non puo' promuovere una configurazione in live.
"""
import json
import os
import sys
from dataclasses import replace

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf
from research_scripts.gold_risk_5_diagnostic import compact, monte_carlo


OUT_PATH = "server/data_cache/gold_risk_sweep_v1.json"
START_EQUITY = 200.0
RISK_LEVELS = (1.0, 2.0, 3.0, 4.0, 5.0)
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
CANDIDATES = {
    ("TSI", "1h"): {
        "signal_pyramid_max_legs": 1,
        "signal_pyramid_risk_mult": 0.5,
    },
    ("MACD", "4h"): {"allow_flip": True},
}

# Soglie dichiarate prima dello sweep. Il campione minimo e' un gate separato:
# il rischio puo' essere statisticamente tollerabile senza che l'edge sia gia'
# dimostrato su un numero sufficiente di operazioni indipendenti.
SAFETY_GATES = {
    "max_train_dd_pct": 30.0,
    "max_test_dd_pct": 25.0,
    "min_stress_profit_factor": 1.0,
    "max_mc_lose_half_pct": 5.0,
    "max_mc_median_dd_pct": 30.0,
    "min_broker_trade_coverage_pct": 100.0,
}
MIN_TEST_TRADES = 30
MAX_ACTUAL_TRADE_RISK_PCT = 5.0


def research_spec(volume_min):
    """Scenario 1:500; volume/tick/contratto vanno verificati sul broker."""
    return replace(
        bf.XAUUSD_HIGH_LEVERAGE_001,
        name=f"XAUUSD high-leverage research min={volume_min}",
        volume_min=volume_min,
        volume_step=volume_min,
    )


def compact_replay(result):
    return {key: value for key, value in result.items() if key != "trade_returns"}


def safety_failures(row):
    """Restituisce gate falliti senza modificare o riordinare i risultati."""
    failures = []
    broker = row["broker_aware_min_001"]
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
    if (broker["test_trade_coverage_pct"] <
            SAFETY_GATES["min_broker_trade_coverage_pct"]):
        failures.append("broker_trade_coverage")
    return failures


def evaluate_level(strategy, timeframe, params, risk_pct):
    windows = {}
    raw_windows = {}
    for name, bar_range in RANGES.items():
        result = bt.run_backtest(
            symbol="XAUUSD",
            strategy=strategy,
            timeframe=timeframe,
            start_equity=START_EQUITY,
            risk_pct=risk_pct,
            require_real_data=True,
            bar_range=bar_range,
            **COSTS,
            **params,
        )
        raw_windows[name] = result
        windows[name] = compact(result)

    stress = bt.run_backtest(
        symbol="XAUUSD",
        strategy=strategy,
        timeframe=timeframe,
        start_equity=START_EQUITY,
        risk_pct=risk_pct,
        require_real_data=True,
        bar_range=RANGES["test"],
        **STRESS,
        **params,
    )
    spec_001 = research_spec(0.01)
    spec_0001 = research_spec(0.001)
    spec_00001 = research_spec(0.0001)
    replay_windows_raw = {
        name: bf.replay_trades(
            result["trade_list"], spec_0001,
            start_equity=START_EQUITY, round_up_below_min=True,
            max_trade_risk_pct=MAX_ACTUAL_TRADE_RISK_PCT,
        )
        for name, result in raw_windows.items()
    }
    replay_stress_raw = bf.replay_trades(
        stress["trade_list"], spec_0001,
        start_equity=START_EQUITY, round_up_below_min=True,
        max_trade_risk_pct=MAX_ACTUAL_TRADE_RISK_PCT,
    )
    test_trades = windows["test"]["trades"]
    test_coverage = (
        replay_windows_raw["test"]["executed_trades"] / test_trades * 100.0
        if test_trades else 0.0
    )
    broker_aware = {
        "assumption": "leverage 1:500, min/step 0.001, force min, total risk cap 5%",
        "windows": {
            name: compact_replay(result)
            for name, result in replay_windows_raw.items()
        },
        "stress": compact_replay(replay_stress_raw),
        "test_trade_coverage_pct": round(test_coverage, 1),
    }
    row = {
        "risk_pct": risk_pct,
        "windows": windows,
        "stress": compact(stress),
        "monte_carlo": monte_carlo(replay_windows_raw["test"]["trade_returns"]),
        "broker_aware_min_001": broker_aware,
        "broker_min_001_feasibility": bf.evaluate_trades(
            raw_windows["test"]["trade_list"], spec_001
        ),
        "broker_min_0001_feasibility": bf.evaluate_trades(
            raw_windows["test"]["trade_list"], spec_0001
        ),
        "broker_min_00001_feasibility": bf.evaluate_trades(
            raw_windows["test"]["trade_list"], spec_00001
        ),
    }
    row["safety_failures"] = safety_failures(row)
    row["safety_pass"] = not row["safety_failures"]
    row["sample_pass"] = (
        replay_windows_raw["test"]["executed_trades"] >= MIN_TEST_TRADES
    )
    row["verdict"] = (
        "REJECT_SAFETY"
        if row["safety_failures"]
        else "PROVISIONAL_INSUFFICIENT_SAMPLE"
        if not row["sample_pass"]
        else "RESEARCH_PASS"
    )
    return row


def main():
    candidates = []
    for (strategy, timeframe), params in CANDIDATES.items():
        levels = [
            evaluate_level(strategy, timeframe, params, risk_pct)
            for risk_pct in RISK_LEVELS
        ]
        passing = [row["risk_pct"] for row in levels if row["safety_pass"]]
        candidates.append(
            {
                "strategy": strategy,
                "timeframe": timeframe,
                "params": params,
                "levels": levels,
                "highest_safety_pass_risk_pct": max(passing) if passing else None,
                "five_pct_verdict": levels[-1]["verdict"],
            }
        )

    artifact = {
        "schema_version": 1,
        "purpose": "GOLD risk sweep; research only; never auto-deploy",
        "symbol": "XAUUSD",
        "start_equity": START_EQUITY,
        "risk_levels_pct": list(RISK_LEVELS),
        "safety_gates": SAFETY_GATES,
        "minimum_test_trades": MIN_TEST_TRADES,
        "leverage_assumption": 500.0,
        "max_actual_trade_risk_pct": MAX_ACTUAL_TRADE_RISK_PCT,
        "contract_assumption_status": "UNVERIFIED_BROKER_SPEC",
        "candidates": candidates,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
