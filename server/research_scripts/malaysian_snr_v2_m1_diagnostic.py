#!/usr/bin/env python3
"""Very-short M15 -> M1 Malaysian SNR diagnostic on a frozen Yahoo feed.

Yahoo exposes only a few recent days at one-minute resolution.  Consequently
this script records signal density and cost sensitivity, never a promotion
verdict.  The snapshot is frozen before the backtests for reproducibility.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sys
import time

sys.path.insert(0, "server")

import backtest as bt
import sweep
from research_scripts.malaysian_snr_v2 import variant_configs
from research_scripts.malaysian_snr_v2_backtest import _run
from research_scripts.malaysian_snr_v2_low_tf import DEV_FOLDS, _assessment, _quality


OUT_PATH = "server/data_cache/malaysian_snr_v2_m1_diagnostic_v1.json"
SCOPE = {
    "timeframe": "1m",
    "base_minutes": 1,
    "setup_minutes": 15,
    "minimum_development_trades": 24,
    "minimum_final_trades": 5,
    "description": "source hierarchy: M15 fresh SNR -> M1 confirmation/entry",
}
COSTS = {
    "none": bt.COST_PRESETS["none"],
    "ecn": bt.COST_PRESETS["ecn"],
    "retail_standard": bt.COST_PRESETS["retail_standard"],
    "stress": bt.COST_PRESETS["stress"],
}


def _ensure_snapshot():
    def sanitize(candles):
        best_by_time = {}
        duplicate_times = set()
        for row in candles:
            timestamp = row["time"]
            if timestamp in best_by_time:
                duplicate_times.add(timestamp)
            previous = best_by_time.get(timestamp)
            if (previous is None or
                    row["high"] - row["low"] > previous["high"] - previous["low"]):
                best_by_time[timestamp] = row
        # Yahoo appends a live quote with the same minute as the latest
        # closed/in-progress candle.  That minute is not a valid closed bar.
        latest = max(best_by_time) if best_by_time else None
        if latest in duplicate_times:
            best_by_time.pop(latest, None)
        return [best_by_time[key] for key in sorted(best_by_time)]

    frozen = bt._load_snapshot("XAUUSD", "1m")
    if frozen:
        candles, source = frozen
        clean = sanitize(candles)
        if clean != candles:
            source = bt._save_snapshot("XAUUSD", "1m", clean)
        return clean, source
    raw, source = sweep.fetch_yahoo("XAUUSD", "1m", "7d")
    if source == "synthetic" or len(raw) < 100:
        raise RuntimeError("dataset reale M1 non disponibile")
    candles = sanitize([{
        "time": time.strftime("%Y-%m-%d %H:%M", time.gmtime(row["t"])),
        "open": row["o"],
        "high": row["h"],
        "low": row["l"],
        "close": row["c"],
    } for row in raw])[-bt._REAL_BARS_CAP:]
    snapshot_source = bt._save_snapshot("XAUUSD", "1m", candles)
    return candles, snapshot_source


def _compact(run):
    return {"metrics": run["metrics"], "funnel": run["funnel"]}


def run_diagnostic():
    candles, source = _ensure_snapshot()
    configs = variant_configs(base_minutes=1, setup_minutes=15)
    variants = []
    for variant, config in configs.items():
        cost_rows = {}
        for cost_name, costs in COSTS.items():
            cost_rows[cost_name] = _compact(_run(
                SCOPE, config, rr=2.0, risk_pct=1.0, costs=costs))
        folds = [
            _compact(_run(
                SCOPE, config, rr=2.0, risk_pct=1.0,
                bar_range=fold, costs=bt.COST_PRESETS["ecn"]))
            for fold in DEV_FOLDS
        ]
        variants.append({
            "variant": variant,
            "config": config.__dict__,
            "cost_sensitivity_full_sample": cost_rows,
            "development_folds_ecn": folds,
            "development_assessment_ecn": _assessment(
                folds, SCOPE["minimum_development_trades"]),
        })
    variants.sort(key=lambda row: (
        row["development_assessment_ecn"]["eligible"],
        row["development_assessment_ecn"]["positive_folds"],
        row["development_assessment_ecn"]["score"],
        row["development_assessment_ecn"]["total_trades"],
    ), reverse=True)
    return {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2",
        "symbol": "XAUUSD",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "dataset": {
            "source": source,
            "quality": _quality(candles, 1),
        },
        "development_folds": DEV_FOLDS,
        "variants": variants,
        "verdict": "DIAGNOSTIC_ONLY_M1_SHORT_FEED",
        "limitations": [
            "the M1 Yahoo window contains only a few recent trading days",
            "fold metrics reset indicators and may contain too few setup bars",
            "the ECN preset omits per-lot commission and is optimistic",
            "no M1 result from this artifact may promote a live strategy",
        ],
    }


def main():
    artifact = run_diagnostic()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    rows = []
    for variant in artifact["variants"]:
        rows.append({
            "variant": variant["variant"],
            "none": variant["cost_sensitivity_full_sample"]["none"]["metrics"],
            "ecn": variant["cost_sensitivity_full_sample"]["ecn"]["metrics"],
            "retail": variant[
                "cost_sensitivity_full_sample"]["retail_standard"]["metrics"],
        })
    print(json.dumps({
        "output": OUT_PATH,
        "dataset": artifact["dataset"],
        "verdict": artifact["verdict"],
        "rows": rows,
    }, indent=2))


if __name__ == "__main__":
    main()
