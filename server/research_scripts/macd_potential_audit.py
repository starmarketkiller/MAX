#!/usr/bin/env python3
"""Audit sequenziale MACD H4 su XAUUSD, senza selezione sul test.

Il test confronta un numero piccolo di ipotesi dichiarate prima dell'esecuzione.
La configurazione viene scelta soltanto sul TRAIN; VALIDATION puo' fermare il
processo. Il vecchio TEST e' gia' stato osservato in ricerche precedenti, quindi
viene etichettato come holdout riusato e non come prova finale incontaminata.
"""
import json
import os
import sys
from collections import Counter
from dataclasses import replace

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf
from research_scripts.gold_risk_5_diagnostic import monte_carlo, trade_returns


OUT_PATH = "server/data_cache/macd_potential_audit_v1.json"
STRATEGY = "MACD"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 30

# Il profilo live e' un'approssimazione a barre: l'EA modifica gli stop tick by
# tick e risolve proposte concorrenti per priorita'. Il motore Python usa il
# close della barra per l'attivazione e OHLC per il fill.
PROFILES = {
    "mt5_live_profile_bar_approx": {
        "atr_sl": 2.0,
        "atr_tp": 8.0,
        "breakeven_r": 1.0,
        "trailing_atr": 1.5,
        "trailing_activate_atr": 1.0,
        "allow_flip": False,
    },
    "mt5_profile_without_atr_overlay": {
        "atr_sl": 2.0,
        "atr_tp": 8.0,
        "breakeven_r": 1.0,
        "trailing_atr": 0.0,
        "trailing_activate_atr": 0.0,
        "allow_flip": False,
    },
    "historical_pre_17_07": {
        "atr_sl": 2.0,
        "atr_tp": 3.0,
        "breakeven_r": 0.0,
        "trailing_atr": 0.0,
        "trailing_activate_atr": 0.0,
        "allow_flip": False,
    },
    "legacy_research_candidate": {
        "atr_sl": 1.5,
        "atr_tp": 3.0,
        "breakeven_r": 0.0,
        "trailing_atr": 0.0,
        "trailing_activate_atr": 0.0,
        "allow_flip": True,
    },
    "live_profile_with_flip_hypothesis": {
        "atr_sl": 2.0,
        "atr_tp": 8.0,
        "breakeven_r": 1.0,
        "trailing_atr": 1.5,
        "trailing_activate_atr": 1.0,
        "allow_flip": True,
    },
}


def _run(profile, bar_range, risk_pct=BASE_RISK_PCT, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD",
        strategy=STRATEGY,
        timeframe=TIMEFRAME,
        start_equity=START_EQUITY,
        risk_pct=risk_pct,
        require_real_data=True,
        bar_range=bar_range,
        max_hold=40,
        **costs,
        **profile,
    )


def _r_stats(trades):
    rs = [float(trade.get("r", 0.0)) for trade in trades]
    positive = sum(value for value in rs if value > 0)
    negative = abs(sum(value for value in rs if value < 0))
    return {
        "trades": len(rs),
        "win_rate_pct": round(sum(value > 0 for value in rs) / len(rs) * 100.0, 1)
        if rs else 0.0,
        "expectancy_r": round(sum(rs) / len(rs), 3) if rs else 0.0,
        "sum_r": round(sum(rs), 2),
        "profit_factor_r": round(positive / negative, 2) if negative else None,
    }


def _diagnostics(result):
    trades = result["trade_list"]
    sides = {
        side: _r_stats([trade for trade in trades if trade["side"] == side])
        for side in ("BUY", "SELL")
    }
    return {
        "data_source": result["data_source"],
        "trades": result["trades"],
        "profit_factor": result["profit_factor"],
        "expectancy_r": result["expectancy_r"],
        "return_pct": result["return_pct"],
        "max_dd_pct": result["max_dd_pct"],
        "win_rate": result["win_rate"],
        "avg_loss_mfe_r": result["avg_loss_mfe_r"],
        "near_miss_loss_pct": result["near_miss_loss_pct"],
        "by_side": sides,
        "exit_reasons": dict(Counter(trade["reason"] for trade in trades)),
    }


def select_train_profile(train_rows):
    """Seleziona soltanto da metriche TRAIN; nessun holdout e' un argomento."""
    eligible = [
        row for row in train_rows
        if row["metrics"]["trades"] >= MIN_TRAIN_TRADES
        and (row["metrics"]["profit_factor"] or 0.0) > 1.0
        and row["metrics"]["expectancy_r"] > 0.0
    ]
    if not eligible:
        return None
    return max(
        eligible,
        key=lambda row: (
            row["metrics"]["expectancy_r"],
            row["metrics"]["profit_factor"] or 0.0,
            -row["metrics"]["max_dd_pct"],
        ),
    )["profile"]


def validation_pass(metrics):
    return not validation_failures(metrics)


def validation_failures(metrics):
    failures = []
    if metrics["trades"] < MIN_VALIDATION_TRADES:
        failures.append("insufficient_validation_sample")
    if (metrics["profit_factor"] or 0.0) < 1.0:
        failures.append("validation_profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("validation_expectancy")
    return failures


def _research_spec(volume_min=0.001):
    return replace(
        bf.XAUUSD_HIGH_LEVERAGE_001,
        name=f"XAUUSD audit 1:500 min={volume_min}",
        volume_min=volume_min,
        volume_step=volume_min,
    )


def _compact_replay(result):
    return {key: value for key, value in result.items() if key != "trade_returns"}


def _risk_sweep(profile):
    rows = []
    spec = _research_spec(0.001)
    for risk_pct in (1.0, 2.0, 3.0, 4.0, 5.0):
        train = _run(profile, RANGES["train"], risk_pct=risk_pct)
        test = _run(profile, RANGES["test"], risk_pct=risk_pct)
        stress = _run(profile, RANGES["test"], risk_pct=risk_pct, costs=STRESS)
        replay = bf.replay_trades(
            test["trade_list"], spec, start_equity=START_EQUITY,
            round_up_below_min=True, max_trade_risk_pct=5.0)
        mc = monte_carlo(replay["trade_returns"])
        failures = []
        if train["max_dd_pct"] > 30.0:
            failures.append("train_dd")
        if test["max_dd_pct"] > 25.0:
            failures.append("test_dd")
        if (stress["profit_factor"] or 0.0) < 1.0:
            failures.append("stress_profit_factor")
        if replay["executed_trades"] < MIN_TEST_TRADES:
            failures.append("insufficient_test_sample")
        if mc and mc["p_lose_half_account_pct"] > 5.0:
            failures.append("mc_lose_half")
        rows.append({
            "risk_pct": risk_pct,
            "train": _diagnostics(train),
            "test": _diagnostics(test),
            "stress": _diagnostics(stress),
            "broker_replay_min_0001": _compact_replay(replay),
            "monte_carlo": mc,
            "failures": failures,
            "pass": not failures,
        })
    return rows


def run_audit():
    candles, dataset_source = bt._fetch_real(
        "XAUUSD", TIMEFRAME, require_real=True)
    train_rows = []
    for name, profile in PROFILES.items():
        result = _run(profile, RANGES["train"])
        train_rows.append({
            "profile": name,
            "params": profile,
            "metrics": _diagnostics(result),
        })

    selected = select_train_profile(train_rows)
    artifact = {
        "schema_version": 1,
        "strategy": STRATEGY,
        "timeframe": TIMEFRAME,
        "symbol": "XAUUSD",
        "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "signal_contract": "MT5 iMACD 12/26/9; signal SMA; zero and EMA200 gates",
        "execution_audit": {
            "fresh_signals": 107,
            "fresh_trade_opens": 65,
            "fresh_blocked": 42,
            "fresh_opportunity_loss_pct": 39.3,
            "primary_blocker": "ALREADY_IN_POSITION",
        },
        "train_profiles": train_rows,
        "selected_on_train_only": selected,
        "holdout_policy": {
            "validation_min_trades": MIN_VALIDATION_TRADES,
            "test_min_trades": MIN_TEST_TRADES,
            "test_contamination": "REUSED_HOLDOUT_NOT_PRISTINE",
        },
        "dataset": {
            "source": dataset_source,
            "bars": len(candles),
            "first_bar": candles[0]["time"],
            "last_bar": candles[-1]["time"],
            "coverage_note": "validation is only 20% of the frozen bars",
        },
        "engine_limitations": [
            "MT5 trailing is tick-based; Python approximation is bar-close/OHLC",
            "MT5 proposal priority between breakeven and ATR trail is not reproduced exactly",
            "historical test window was already inspected in prior research",
            "broker contract fields remain assumptions until exported from the target broker",
        ],
    }
    if selected is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_EDGE"
        return artifact

    profile = PROFILES[selected]
    validation_raw = _run(profile, RANGES["validation"])
    validation = _diagnostics(validation_raw)
    artifact["validation"] = validation
    val_failures = validation_failures(validation)
    artifact["validation_failures"] = val_failures
    if val_failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if val_failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED"
        )
        return artifact

    test_raw = _run(profile, RANGES["test"])
    stress_raw = _run(profile, RANGES["test"], costs=STRESS)
    artifact["test"] = _diagnostics(test_raw)
    artifact["stress"] = _diagnostics(stress_raw)
    artifact["broker_feasibility"] = {
        "min_001": bf.evaluate_trades(test_raw["trade_list"], _research_spec(0.01)),
        "min_0001": bf.evaluate_trades(test_raw["trade_list"], _research_spec(0.001)),
        "min_00001": bf.evaluate_trades(test_raw["trade_list"], _research_spec(0.0001)),
    }
    artifact["risk_sweep"] = _risk_sweep(profile)
    sample_ok = artifact["test"]["trades"] >= MIN_TEST_TRADES
    artifact["verdict"] = (
        "PROVISIONAL_EDGE_INSUFFICIENT_TEST_SAMPLE"
        if not sample_ok else "RESEARCH_PASS_REUSED_HOLDOUT"
    )
    return artifact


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
