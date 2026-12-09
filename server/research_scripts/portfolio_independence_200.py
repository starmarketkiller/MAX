#!/usr/bin/env python3
"""Fattibilita' contratto e indipendenza dei candidati robusti schema 2."""
import json
import math
import os
import sys
from dataclasses import replace
from datetime import datetime

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf

MATRIX_PATH = "server/data_cache/execution_matrix_200_all_v2.json"
OUT_PATH = "server/data_cache/portfolio_independence_200_v1.json"
TEST_RANGE = (0.8, 1.0)
START_EQUITY = 200.0
RISK_PCT = 0.5
COSTS = bt.COST_PRESETS["retail_standard"]
MIN_INDEPENDENCE_TRADES = 30
MAX_ABS_WEEKLY_CORRELATION = 0.35
MAX_INTERVAL_OVERLAP = 0.35


def _parse_time(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _week_key(value):
    dt = _parse_time(value)
    year, week, _ = dt.isocalendar()
    return f"{year}-W{week:02d}"


def _weekly_returns(trades):
    out = {}
    for trade in trades:
        key = _week_key(trade["closeTime"])
        out[key] = out.get(key, 0.0) + trade["pnl"] / START_EQUITY
    return out


def pearson(xs, ys):
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    dx, dy = [x - mx for x in xs], [y - my for y in ys]
    den = math.sqrt(sum(x * x for x in dx) * sum(y * y for y in dy))
    return sum(x * y for x, y in zip(dx, dy)) / den if den > 1e-12 else None


def _interval_overlap(a, b):
    def overlaps(x, y):
        return (_parse_time(x["openTime"]) <= _parse_time(y["closeTime"]) and
                _parse_time(y["openTime"]) <= _parse_time(x["closeTime"]))
    if not a or not b:
        return 0.0
    share_a = sum(any(overlaps(x, y) for y in b) for x in a) / len(a)
    share_b = sum(any(overlaps(y, x) for x in a) for y in b) / len(b)
    return (share_a + share_b) / 2.0


def independence(a, b):
    wa, wb = _weekly_returns(a), _weekly_returns(b)
    weeks = sorted(set(wa) | set(wb))
    corr = pearson([wa.get(w, 0.0) for w in weeks],
                   [wb.get(w, 0.0) for w in weeks])
    active_a, active_b = set(wa), set(wb)
    simultaneous = active_a & active_b
    active_overlap = (len(simultaneous) / min(len(active_a), len(active_b))
                      if active_a and active_b else 0.0)
    interval_overlap = _interval_overlap(a, b)
    enough = len(a) >= MIN_INDEPENDENCE_TRADES and len(b) >= MIN_INDEPENDENCE_TRADES
    if not enough:
        verdict = "INSUFFICIENT_SAMPLE"
    elif corr is None:
        verdict = "UNDEFINED_CORRELATION"
    elif abs(corr) <= MAX_ABS_WEEKLY_CORRELATION and interval_overlap <= MAX_INTERVAL_OVERLAP:
        verdict = "INDEPENDENT"
    else:
        verdict = "CORRELATED_OR_OVERLAPPING"
    return {
        "verdict": verdict, "trades_a": len(a), "trades_b": len(b),
        "weeks": len(weeks),
        "weekly_return_correlation": round(corr, 3) if corr is not None else None,
        "simultaneous_active_week_pct": round(active_overlap * 100.0, 1),
        "interval_overlap_pct": round(interval_overlap * 100.0, 1),
        "thresholds": {
            "min_trades_each": MIN_INDEPENDENCE_TRADES,
            "max_abs_weekly_correlation": MAX_ABS_WEEKLY_CORRELATION,
            "max_interval_overlap_pct": MAX_INTERVAL_OVERLAP * 100.0,
        },
    }


def _candidate_runs():
    with open(MATRIX_PATH, encoding="utf-8") as f:
        rows = json.load(f)["results"]
    candidates = [r for r in rows if r["verdict"] == "BROKER_FAIL"]
    runs = []
    for row in candidates:
        params = row["selected_params"]
        result = bt.run_backtest(
            symbol="XAUUSD", strategy=row["strategy"], timeframe=row["timeframe"],
            start_equity=START_EQUITY, risk_pct=RISK_PCT,
            require_real_data=True, bar_range=TEST_RANGE, **COSTS, **params)
        runs.append((row, result))
    return runs


def _contract_sweep(trades):
    rows = []
    for volume_min in (0.01, 0.001, 0.0001):
        spec = replace(
            bf.XAUUSD_RESEARCH_001, name=f"research volume_min={volume_min}",
            volume_min=volume_min, volume_step=volume_min)
        rows.append({
            "volume_min": volume_min,
            **bf.evaluate_trades(trades, spec),
        })
    return rows


def main():
    runs = _candidate_runs()
    candidates = []
    for row, result in runs:
        candidates.append({
            "strategy": row["strategy"], "timeframe": row["timeframe"],
            "variant": row["selected_variant"], "data_source": result["data_source"],
            "test_trades": result["trades"], "test_pf": result["profit_factor"],
            "contract_sweep": _contract_sweep(result["trade_list"]),
        })
    pairs = []
    for i in range(len(runs)):
        for j in range(i + 1, len(runs)):
            arow, arun = runs[i]
            brow, brun = runs[j]
            pairs.append({
                "a": f"{arow['strategy']} {arow['timeframe']}",
                "b": f"{brow['strategy']} {brow['timeframe']}",
                **independence(arun["trade_list"], brun["trade_list"]),
            })
    artifact = {
        "schema_version": 1, "candidates": candidates, "pairs": pairs,
        "promotion_rule": "no pair is independent until sample and correlation gates pass",
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
