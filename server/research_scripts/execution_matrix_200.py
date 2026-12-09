#!/usr/bin/env python3
"""Confronta le modalita' di esecuzione con un conto composto da EUR 200.

La selezione della modalita' vede soltanto TRAIN. VALIDATION applica il gate;
TEST viene aperto una volta sola, esclusivamente per la modalita' selezionata.
Il motore resta espresso in R: questo script misura robustezza e compounding,
non ancora la fattibilita' del lotto minimo di uno specifico broker.
"""
import json
import math
import os
import sys
import argparse

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf


AUDIT_PATH = "server/data_cache/execution_audit_all.json"
OUT_PATH = "server/data_cache/execution_matrix_200_v2.json"
ALL_OUT_PATH = "server/data_cache/execution_matrix_200_all_v2.json"
TRAIN_RANGE = (0.0, 0.6)
VALIDATION_RANGE = (0.6, 0.8)
TEST_RANGE = (0.8, 1.0)
START_EQUITY = 200.0
RISK_PCT = 0.5
MAX_DD_PCT = 12.0
MIN_TRAIN_TRADES = 20
MIN_VALIDATION_TRADES = 7
MIN_TEST_TRADES = 7
TOP_N = 10
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]


# Pyramiding usa meta' del rischio base per ogni gamba aggiuntiva: rischio
# nominale massimo 0.75%, non 1.0%, su un conto iniziale molto piccolo.
VARIANTS = {
    "current": {},
    "flip": {"allow_flip": True},
    "pyramid_safe": {
        "pyramid_max_legs": 1, "pyramid_r": 1.0,
        "pyramid_risk_mult": 0.5,
    },
    "signal_pyramid_safe": {
        "signal_pyramid_max_legs": 1,
        "signal_pyramid_risk_mult": 0.5,
    },
    "flip_pyramid_safe": {
        "allow_flip": True, "pyramid_max_legs": 1,
        "pyramid_r": 1.0, "pyramid_risk_mult": 0.5,
    },
    "flip_signal_pyramid_safe": {
        "allow_flip": True, "signal_pyramid_max_legs": 1,
        "signal_pyramid_risk_mult": 0.5,
    },
}


def _score(result):
    """Score di selezione comparabile anche tra trade con piu' gambe.

    expectancy_r e' una media non pesata per trade, mentre il pyramiding
    cambia capitale a rischio e numero di gambe: puo' quindi divergere dal
    P&L monetario. Usiamo rendimento composto / drawdown, penalizzando i
    campioni sotto 30 trade.
    """
    if not result or result["trades"] < MIN_TRAIN_TRADES:
        return -1e9
    return_pct = result.get("return_pct") or 0.0
    if return_pct <= 0.0:
        return -1e9
    dd = result.get("max_dd_pct") or 0.0
    sample_penalty = min(1.0, math.sqrt(result["trades"] / 30.0))
    return (return_pct / max(dd, 1.0)) * sample_penalty


def _compact(result):
    if result is None:
        return None
    return {k: result.get(k) for k in (
        "trades", "profit_factor", "expectancy_r", "win_rate",
        "return_pct", "final_equity", "max_dd_pct", "sharpe", "data_source",
    )}


def _gate(result, min_trades, max_dd_pct=MAX_DD_PCT):
    if result["trades"] < min_trades:
        return False, f"campione insufficiente ({result['trades']}<{min_trades})"
    if (result.get("profit_factor") or 0.0) < 1.0:
        return False, "profit factor sotto 1.0"
    if (result.get("expectancy_r") or 0.0) <= 0.0:
        return False, "expectancy non positiva"
    if result.get("max_dd_pct", 100.0) > max_dd_pct:
        return False, f"drawdown sopra {max_dd_pct}%"
    if result.get("final_equity", 0.0) <= 0.0:
        return False, "conto esaurito"
    return True, "gate superato"


def _load_targets(limit=TOP_N):
    with open(AUDIT_PATH, encoding="utf-8") as f:
        artifact = json.load(f)
    rows = artifact.get("results", artifact.get("rows", []))
    if isinstance(rows, dict):
        rows = [row for timeframes in rows.values() for row in timeframes.values()]
    eligible = [r for r in rows if r.get("fresh_theoretical_signals", 0) > 0]
    eligible.sort(key=lambda r: r.get("fresh_opportunity_loss_pct", 0.0), reverse=True)
    selected = eligible if limit is None else eligible[:limit]
    return [(r["strategy"], r["tf"]) for r in selected]


def _write_artifact(path, results):
    artifact = {
        "schema_version": 2,
        "protocol": {
            "start_equity": START_EQUITY, "risk_pct": RISK_PCT,
            "max_dd_pct": MAX_DD_PCT, "train_range": TRAIN_RANGE,
            "validation_range": VALIDATION_RANGE, "test_range": TEST_RANGE,
            "cost_preset": "retail_standard", "test_stress_preset": "stress",
            "test_access": "selected variant only after validation pass",
            "broker_lot_feasibility": "research profile; replace with live SymbolInfo values",
            "broker_spec": bf.XAUUSD_RESEARCH_001.to_dict(),
            "real_data_required": True,
        },
        "variants": VARIANTS, "results": results,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2, sort_keys=True)
    os.replace(tmp_path, path)


def _load_checkpoint(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            artifact = json.load(f)
        if artifact.get("schema_version") != 2:
            return {}
        rows = artifact.get("results", [])
        return {f"{r['strategy']}|{r['timeframe']}": r for r in rows}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def evaluate(strategy, timeframe, data_provider="frozen_yahoo",
             data_path=None, data_timeframe=None, symbol="XAUUSD",
             costs=None, stress_costs=None, broker_spec=None,
             start_equity=START_EQUITY, risk_pct=RISK_PCT,
             max_dd_pct=MAX_DD_PCT):
    costs = costs or COSTS
    stress_costs = stress_costs or STRESS
    broker_spec = broker_spec or bf.XAUUSD_RESEARCH_001
    common = dict(
        symbol=symbol, strategy=strategy, timeframe=timeframe,
        start_equity=start_equity, risk_pct=risk_pct,
        require_real_data=True, data_provider=data_provider,
        data_path=data_path, data_timeframe=data_timeframe, **costs,
    )
    train = {}
    for name, params in VARIANTS.items():
        raw = bt.run_backtest(**common, bar_range=TRAIN_RANGE, **params)
        train[name] = raw

    selected = max(VARIANTS, key=lambda name: _score(train[name]))
    selected_params = VARIANTS[selected]
    train_ok, train_reason = _gate(train[selected], MIN_TRAIN_TRADES, max_dd_pct)
    validation = test = test_stress = None
    verdict = "FAIL"
    reason = f"TRAIN: {train_reason}"

    if train_ok:
        validation = bt.run_backtest(
            **common, bar_range=VALIDATION_RANGE, **selected_params)
        validation_ok, validation_reason = _gate(
            validation, MIN_VALIDATION_TRADES, max_dd_pct)
        reason = f"VALIDATION: {validation_reason}"
        if validation_ok:
            test = bt.run_backtest(
                **common, bar_range=TEST_RANGE, **selected_params)
            stress_common = dict(common)
            stress_common.update(stress_costs)
            test_stress = bt.run_backtest(
                **stress_common, bar_range=TEST_RANGE, **selected_params)
            test_ok, test_reason = _gate(test, MIN_TEST_TRADES, max_dd_pct)
            stress_ok, stress_reason = _gate(test_stress, MIN_TEST_TRADES, max_dd_pct)
            reason = f"TEST: {test_reason}; STRESS: {stress_reason}"
            verdict = "PASS" if test_ok and stress_ok else "FAIL"
            if verdict == "PASS":
                broker_test = bf.evaluate_trades(
                    test.get("trade_list", []), broker_spec)
                broker_stress = bf.evaluate_trades(
                    test_stress.get("trade_list", []), broker_spec)
                if (broker_test["executable_pct"] < 100.0 or
                        broker_stress["executable_pct"] < 100.0):
                    verdict = "BROKER_FAIL"
                    reason += (f"; BROKER: {broker_test['executable_pct']}% "
                               "gambe eseguibili senza superare il rischio")

    return {
        "strategy": strategy,
        "symbol": symbol,
        "start_equity": start_equity,
        "risk_pct": risk_pct,
        "max_dd_gate_pct": max_dd_pct,
        "timeframe": timeframe,
        "selected_variant": selected,
        "selected_params": selected_params,
        "verdict": verdict,
        "reason": reason,
        "train_variants": {
            name: {**_compact(result), "selection_score": round(_score(result), 4)}
            for name, result in train.items()
        },
        "validation": _compact(validation),
        "test": _compact(test),
        "test_stress": _compact(test_stress),
        "broker_test": (bf.evaluate_trades(test.get("trade_list", []), broker_spec)
                        if test else None),
        "broker_test_stress": (bf.evaluate_trades(
            test_stress.get("trade_list", []), broker_spec)
            if test_stress else None),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="valuta tutte le combinazioni eleggibili")
    args = parser.parse_args()
    path = ALL_OUT_PATH if args.all else OUT_PATH
    targets = _load_targets(limit=None if args.all else TOP_N)
    checkpoint = _load_checkpoint(path)
    results = []
    for index, (strategy, timeframe) in enumerate(targets, 1):
        key = f"{strategy}|{timeframe}"
        result = checkpoint.get(key)
        if result is None:
            result = evaluate(strategy, timeframe)
            checkpoint[key] = result
        results.append(result)
        _write_artifact(path, results)
        print(
            f"[{index}/{len(targets)}] {strategy} {timeframe}: "
            f"{result['selected_variant']} -> {result['verdict']} "
            f"({result['reason']})",
            flush=True,
        )

    _write_artifact(path, results)
    print(f"Artefatto: {path}")


if __name__ == "__main__":
    main()
