#!/usr/bin/env python3
"""Matrice completa GOLD, EUR 200, rischio nominale 5%, leva 1:500.

La selezione della variante usa soltanto TRAIN. VALIDATION e TEST rimangono
cronologicamente separati. Ogni risultato viene rigiocato con volume minimo e
step 0.001, arrotondamento al minimo e tetto di rischio reale del 5% per trade.
"""
import json
import math
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf
from research_scripts.execution_matrix_200 import VARIANTS
from research_scripts.gold_risk_5_diagnostic import monte_carlo


AUDIT_PATH = "server/data_cache/execution_audit_all.json"
OUT_PATH = "server/data_cache/gold_all_strategies_5_v1.json"
START_EQUITY = 200.0
NOMINAL_RISK_PCT = 5.0
MAX_ACTUAL_TRADE_RISK_PCT = 5.0
TRAIN_RANGE = (0.0, 0.6)
VALIDATION_RANGE = (0.6, 0.8)
TEST_RANGE = (0.8, 1.0)
MAX_DD_PCT = 30.0
MIN_TRAIN_TRADES = 20
MIN_VALIDATION_TRADES = 7
MIN_TEST_TRADES = 7
MIN_PROMOTION_TEST_TRADES = 30
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
BROKER_SPEC = bf.BrokerSpec(
    name="XAUUSD offshore research 0.001 lot / leverage 1:500",
    symbol="XAUUSD",
    tick_size=0.01,
    tick_value_per_lot=1.0,
    contract_size=100.0,
    volume_min=0.001,
    volume_step=0.001,
    leverage=500.0,
)


def _targets():
    with open(AUDIT_PATH, encoding="utf-8") as handle:
        artifact = json.load(handle)
    # Non usare summary.rows: quel riepilogo applica min_signals=15 e quindi
    # nasconde proprio le strategie bloccate/rare che questa matrice deve
    # rendicontare. Qui basta almeno un segnale fresco.
    results = artifact.get("results", {})
    rows = [
        {"strategy": strategy, "tf": timeframe}
        for strategy, timeframes in results.items()
        for timeframe, row in timeframes.items()
        if not row.get("error") and row.get("fresh_theoretical_signals", 0) > 0
    ]
    seen = set()
    targets = []
    for row in rows:
        key = (row["strategy"], row["tf"])
        if key not in seen:
            targets.append(key)
            seen.add(key)
    return targets


def _score(result):
    if not result or result["executed_trades"] < MIN_TRAIN_TRADES:
        return -1e9
    if result["return_pct"] <= 0.0:
        return -1e9
    penalty = min(1.0, math.sqrt(result["executed_trades"] / 30.0))
    return result["return_pct"] / max(result["max_dd_pct"], 1.0) * penalty


def _gate(result, minimum_trades):
    if result["executed_trades"] < minimum_trades:
        return False, f"campione insufficiente ({result['executed_trades']}<{minimum_trades})"
    if (result.get("profit_factor") or 0.0) < 1.0:
        return False, "profit factor sotto 1.0"
    if result.get("return_pct", 0.0) <= 0.0:
        return False, "rendimento composto non positivo"
    if result.get("max_dd_pct", 100.0) > MAX_DD_PCT:
        return False, f"drawdown sopra {MAX_DD_PCT}%"
    if result.get("final_equity", 0.0) <= 0.0:
        return False, "conto esaurito"
    return True, "gate superato"


def _compact(raw, replay):
    return {
        key: value for key, value in {
            **{k: replay.get(k) for k in (
                "executed_trades", "executed_legs", "skipped_legs",
                "forced_min_legs", "margin_rejected_legs",
                "risk_cap_rejected_legs", "final_equity", "return_pct",
                "max_dd_pct", "profit_factor", "median_trade_risk_pct",
                "max_trade_risk_pct",
            )},
            "raw_signal_trades": raw.get("trades"),
            "data_source": raw.get("data_source"),
        }.items()
    }


def _run(strategy, timeframe, params, bar_range, cost_preset):
    raw = bt.run_backtest(
        symbol="XAUUSD",
        strategy=strategy,
        timeframe=timeframe,
        start_equity=START_EQUITY,
        risk_pct=NOMINAL_RISK_PCT,
        require_real_data=True,
        data_provider="frozen_yahoo",
        bar_range=bar_range,
        **cost_preset,
        **params,
    )
    replay = bf.replay_trades(
        raw["trade_list"],
        BROKER_SPEC,
        start_equity=START_EQUITY,
        round_up_below_min=True,
        max_trade_risk_pct=MAX_ACTUAL_TRADE_RISK_PCT,
    )
    return raw, replay


def evaluate(strategy, timeframe):
    train = {}
    for name, params in VARIANTS.items():
        raw, replay = _run(strategy, timeframe, params, TRAIN_RANGE, COSTS)
        train[name] = {"raw": raw, "replay": replay}

    selected = max(VARIANTS, key=lambda name: _score(train[name]["replay"]))
    train_selected = train[selected]["replay"]
    train_ok, train_reason = _gate(train_selected, MIN_TRAIN_TRADES)
    validation = test = stress = None
    test_replay_raw = None
    verdict = "FAIL"
    reason = f"TRAIN: {train_reason}"

    if train_ok:
        val_raw, val_replay = _run(
            strategy, timeframe, VARIANTS[selected], VALIDATION_RANGE, COSTS)
        validation = _compact(val_raw, val_replay)
        validation_ok, validation_reason = _gate(
            val_replay, MIN_VALIDATION_TRADES)
        reason = f"VALIDATION: {validation_reason}"
        if validation_ok:
            test_raw, test_replay = _run(
                strategy, timeframe, VARIANTS[selected], TEST_RANGE, COSTS)
            stress_raw, stress_replay = _run(
                strategy, timeframe, VARIANTS[selected], TEST_RANGE, STRESS)
            test = _compact(test_raw, test_replay)
            stress = _compact(stress_raw, stress_replay)
            test_replay_raw = test_replay
            test_ok, test_reason = _gate(test_replay, MIN_TEST_TRADES)
            stress_ok, stress_reason = _gate(stress_replay, MIN_TEST_TRADES)
            reason = f"TEST: {test_reason}; STRESS: {stress_reason}"
            verdict = "PASS" if test_ok and stress_ok else "FAIL"

    test_trades = test["executed_trades"] if test else 0
    return {
        "strategy": strategy,
        "timeframe": timeframe,
        "selected_variant": selected,
        "selected_params": VARIANTS[selected],
        "verdict": verdict,
        "reason": reason,
        "sample_status": (
            "SUFFICIENT" if test_trades >= MIN_PROMOTION_TEST_TRADES
            else "INSUFFICIENT_SAMPLE"
        ),
        "train_variants": {
            name: {
                **_compact(item["raw"], item["replay"]),
                "selection_score": round(_score(item["replay"]), 4),
            }
            for name, item in train.items()
        },
        "validation": validation,
        "test": test,
        "stress": stress,
        "monte_carlo": (
            monte_carlo(test_replay_raw["trade_returns"])
            if verdict == "PASS" and test_replay_raw else None
        ),
    }


def _artifact(results):
    return {
        "schema_version": 1,
        "purpose": "complete GOLD matrix; research only; never auto-deploy",
        "protocol": {
            "start_equity": START_EQUITY,
            "nominal_risk_pct": NOMINAL_RISK_PCT,
            "max_actual_trade_risk_pct": MAX_ACTUAL_TRADE_RISK_PCT,
            "max_dd_pct": MAX_DD_PCT,
            "minimum_promotion_test_trades": MIN_PROMOTION_TEST_TRADES,
            "train_range": TRAIN_RANGE,
            "validation_range": VALIDATION_RANGE,
            "test_range": TEST_RANGE,
            "cost_preset": "retail_standard",
            "stress_preset": "stress",
            "broker_spec": BROKER_SPEC.to_dict(),
            "broker_spec_status": "USER_LEVERAGE_WITH_RESEARCH_CONTRACT_ASSUMPTIONS",
            "selection_rule": "variant selected on TRAIN only",
        },
        "variants": VARIANTS,
        "results": results,
    }


def _save(results):
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(_artifact(results), handle, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)


def main():
    targets = _targets()
    checkpoint = {}
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, encoding="utf-8") as handle:
                previous = json.load(handle)
            checkpoint = {
                f"{row['strategy']}|{row['timeframe']}": row
                for row in previous.get("results", [])
            }
        except (OSError, ValueError, KeyError, TypeError):
            checkpoint = {}

    results = []
    for index, (strategy, timeframe) in enumerate(targets, 1):
        key = f"{strategy}|{timeframe}"
        row = checkpoint.get(key)
        if row is None:
            row = evaluate(strategy, timeframe)
            checkpoint[key] = row
        results.append(row)
        _save(results)
        print(
            f"[{index}/{len(targets)}] {strategy} {timeframe}: "
            f"{row['selected_variant']} -> {row['verdict']} ({row['reason']})",
            flush=True,
        )
    print(f"Artefatto: {OUT_PATH}")


if __name__ == "__main__":
    main()
