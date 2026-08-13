#!/usr/bin/env python3
"""Matrice completa EURUSD con vincoli retail UE e conto da 200."""
import json
import os
import sys
import time

sys.path.insert(0, "server")
sys.path.insert(0, "server/research_scripts")
import backtest as bt
import broker_feasibility as bf
import execution_matrix_200 as matrix

SYMBOL = "EURUSD"
TIMEFRAMES = ("1h", "4h", "1d", "1wk")
OUT_PATH = "server/data_cache/cross_symbol_eurusd_200_v1.json"
SCHEMA_VERSION = 1
RETAIL_COSTS = {"spread_price": 0.00012, "commission_r": 0.0,
                "slippage_price": 0.00002}
STRESS_COSTS = {"spread_price": 0.00025, "commission_r": 0.0,
                "slippage_price": 0.00005}


def _targets():
    return [(strategy, tf) for strategy in sorted(bt.STRATEGIES) for tf in TIMEFRAMES]


def _artifact(results):
    return {
        "schema_version": SCHEMA_VERSION,
        "symbol": SYMBOL,
        "broker_spec": bf.EURUSD_EU_RETAIL_001.to_dict(),
        "cost_assumptions": {"retail": RETAIL_COSTS, "stress": STRESS_COSTS},
        "cost_note": "research assumptions pending chosen regulated broker",
        "results": results,
    }


def _write(results):
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_artifact(results), f, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)


def _checkpoint():
    if not os.path.exists(OUT_PATH):
        return {}
    try:
        artifact = json.load(open(OUT_PATH, encoding="utf-8"))
        if artifact.get("schema_version") != SCHEMA_VERSION:
            return {}
        return {f"{r['strategy']}|{r['timeframe']}": r
                for r in artifact.get("results", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def main():
    checkpoint = _checkpoint()
    results = []
    targets = _targets()
    t0 = time.time()
    for index, (strategy, timeframe) in enumerate(targets, 1):
        key = f"{strategy}|{timeframe}"
        result = checkpoint.get(key)
        if result is None:
            try:
                result = matrix.evaluate(
                    strategy, timeframe, symbol=SYMBOL,
                    costs=RETAIL_COSTS, stress_costs=STRESS_COSTS,
                    broker_spec=bf.EURUSD_EU_RETAIL_001)
            except Exception as exc:
                result = {"strategy": strategy, "timeframe": timeframe,
                          "symbol": SYMBOL, "verdict": "ERROR", "reason": str(exc)}
            if result["verdict"] != "ERROR":
                checkpoint[key] = result
        results.append(result)
        _write(results)
        print(f"[{index}/{len(targets)}] {strategy} {timeframe}: "
              f"{result['verdict']} ({time.time()-t0:.1f}s)", flush=True)
    print(f"Artefatto: {OUT_PATH}")


if __name__ == "__main__":
    main()
