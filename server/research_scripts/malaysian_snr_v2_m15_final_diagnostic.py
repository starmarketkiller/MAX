#!/usr/bin/env python3
"""Explain the sealed-fold failures of the selected H1 -> M15 candidate.

This script is deliberately diagnostic.  It reads the already-opened final
fold and classifies the trades; it does not rank, mutate, or re-select any
parameter from that fold.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import os
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import (
    MalaysianSNRV2Config,
    MalaysianSNRV2Signal,
)
from research_scripts.malaysian_snr_v2_backtest import STRATEGY, SYMBOL
from research_scripts.malaysian_snr_v2_low_tf import DEV_FOLDS, FINAL_FOLD, SCOPES


TUNING_PATH = "server/data_cache/malaysian_snr_v2_m15_tuning_v1.json"
OUT_PATH = "server/data_cache/malaysian_snr_v2_m15_final_diagnostic_v1.json"
SCOPE = SCOPES["h1_setup_m15_execution"]


def _session(timestamp):
    hour = int(timestamp.split(" ")[1].split(":")[0])
    if hour < 7:
        return "ASIAN"
    if hour < 12:
        return "LONDON"
    if hour < 15:
        return "OVERLAP"
    if hour < 20:
        return "NY"
    return "AFTERNY"


def _aggregate(rows, field):
    buckets = defaultdict(list)
    for row in rows:
        buckets[str(row[field])].append(row)
    output = {}
    for key, items in sorted(buckets.items()):
        gross = sum(row["r_gross"] for row in items)
        net = sum(row["r_net"] for row in items)
        output[key] = {
            "trades": len(items),
            "wins": sum(row["pnl"] > 0 for row in items),
            "losses": sum(row["pnl"] < 0 for row in items),
            "gross_r": round(gross, 4),
            "net_r": round(net, 4),
            "mean_mfe_r_losses": round(
                sum(row["mfe_r"] for row in items if row["pnl"] < 0)
                / max(1, sum(row["pnl"] < 0 for row in items)),
                4,
            ),
        }
    return output


def _diagnose_fold(config, rr, bar_range):
    engine = MalaysianSNRV2Signal(config)
    result = bt.run_backtest(
        symbol=SYMBOL,
        timeframe=SCOPE["timeframe"],
        strategy=STRATEGY,
        start_equity=200.0,
        risk_pct=1.0,
        require_real_data=True,
        bar_range=bar_range,
        entry_mode="next_open",
        htf_filter=False,
        session_filter=None,
        max_hold=48,
        breakeven_r=0.0,
        trailing_atr=0.0,
        signal_overrides={STRATEGY: engine.signal},
        sltp_overrides={STRATEGY: engine.sltp(rr)},
        **bt.COST_PRESETS["ecn"],
    )

    candles = engine._candles
    index_by_time = {row["time"]: i for i, row in enumerate(candles)}
    trades = []
    for trade in result["trade_list"]:
        open_i = index_by_time[trade["openTime"]]
        signal_i = open_i - 1
        setup = engine._setups[signal_i]
        if setup is None:
            raise RuntimeError(
                f"missing setup for trade opened at {trade['openTime']}")
        trades.append({
            "ticket": trade["ticket"],
            "signal_time": candles[signal_i]["time"],
            "open_time": trade["openTime"],
            "close_time": trade["closeTime"],
            "side": trade["side"],
            "session": _session(candles[signal_i]["time"]),
            "origin_family": setup["origin_family"],
            "flipped": bool(setup["flipped"]),
            "touch_number": int(setup["touches"]),
            "zone_created_time": candles[setup["created_i"]]["time"],
            "reason": trade["reason"],
            "pnl": trade["pnl"],
            "r_net": trade["r"],
            "r_gross": trade["r_gross"],
            "mae_r": trade["mae_r"],
            "mfe_r": trade["mfe_r"],
            "risk_distance": trade["leg_risks"][0]["risk_dist"],
        })

    return result, trades


def _classification(rows):
    losers = [row for row in rows if row["pnl"] < 0]
    return {
        "by_origin_family": _aggregate(rows, "origin_family"),
        "by_side": _aggregate(rows, "side"),
        "by_session": _aggregate(rows, "session"),
        "by_touch_number": _aggregate(rows, "touch_number"),
        "failure_shape": {
            "immediate_failures_mfe_below_0_25r": sum(
                row["mfe_r"] < 0.25 for row in losers),
            "near_miss_failures_mfe_at_least_0_5r": sum(
                row["mfe_r"] >= 0.5 for row in losers),
        },
    }


def run_diagnostic():
    with open(TUNING_PATH, encoding="utf-8") as handle:
        tuning = json.load(handle)
    selected = tuning["selected_development"]
    config = MalaysianSNRV2Config(**selected["config"])
    rr = float(tuning["selected_rr"])
    result, trades = _diagnose_fold(config, rr, FINAL_FOLD)
    development_rows = []
    development_folds = []
    for fold_index, fold in enumerate(DEV_FOLDS, 1):
        fold_result, fold_rows = _diagnose_fold(config, rr, fold)
        for row in fold_rows:
            row["development_fold"] = fold_index
        development_rows.extend(fold_rows)
        development_folds.append({
            "fold": fold_index,
            "bar_range": list(fold),
            "trades": fold_result["trades"],
            "wins": fold_result["wins"],
            "losses": fold_result["losses"],
            "profit_factor": fold_result["profit_factor"],
            "expectancy_r": fold_result["expectancy_r"],
        })
    final_classification = _classification(trades)
    development_classification = _classification(development_rows)
    artifact = {
        "schema_version": 1,
        "purpose": "post-seal classification only; never parameter selection",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "final_fold": list(FINAL_FOLD),
        "selected_config": selected["config"],
        "selected_rr": rr,
        "cost_model": "ecn",
        "summary": {
            "trades": result["trades"],
            "wins": result["wins"],
            "losses": result["losses"],
            "profit_factor": result["profit_factor"],
            "expectancy_r": result["expectancy_r"],
            "avg_loss_mfe_r": result["avg_loss_mfe_r"],
            "near_miss_loss_pct": result["near_miss_loss_pct"],
        },
        "development_control": {
            "folds": development_folds,
            **development_classification,
            "trades": development_rows,
        },
        **final_classification,
        "trades": trades,
    }
    return artifact


def main():
    artifact = run_diagnostic()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "summary": artifact["summary"],
        "by_origin_family": artifact["by_origin_family"],
        "by_side": artifact["by_side"],
        "by_session": artifact["by_session"],
        "failure_shape": artifact["failure_shape"],
        "development_by_origin_family": artifact[
            "development_control"]["by_origin_family"],
    }, indent=2))


if __name__ == "__main__":
    main()
