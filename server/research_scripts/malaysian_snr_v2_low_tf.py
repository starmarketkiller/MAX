#!/usr/bin/env python3
"""Low-timeframe Malaysian SNR V2 matrix on the available XAUUSD feeds."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
import statistics
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import variant_configs
from research_scripts.malaysian_snr_v2_backtest import RETAIL, STRESS, _legacy, _run


OUT_PATH = "server/data_cache/malaysian_snr_v2_low_tf_v1.json"
DEV_FOLDS = ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8))
FINAL_FOLD = (0.8, 1.0)
SCOPES = {
    "h1_setup_m15_execution": {
        "timeframe": "15m", "base_minutes": 15, "setup_minutes": 60,
        "minimum_development_trades": 24,
        "minimum_final_trades": 5,
        "description": "source hierarchy: H1 fresh SNR -> M15 confirmation/entry",
    },
    "m30_setup_m5_execution": {
        "timeframe": "5m", "base_minutes": 5, "setup_minutes": 30,
        "minimum_development_trades": 24,
        "minimum_final_trades": 5,
        "description": "source hierarchy: M30 fresh SNR -> M5 confirmation/entry",
    },
}


def _clean_frozen_snapshot(symbol, timeframe, base_minutes):
    """Remove duplicate or live, non-aligned intraday rows before research."""
    frozen = bt._load_snapshot(symbol, timeframe)
    if not frozen:
        return
    candles, _ = frozen
    clean = []
    seen = set()
    for bar in candles:
        timestamp = str(bar["time"])
        dt = datetime.fromisoformat(timestamp)
        if timestamp in seen:
            continue
        if dt.minute % base_minutes or dt.second:
            continue
        seen.add(timestamp)
        clean.append(bar)
    if len(clean) < 60:
        raise RuntimeError(
            f"snapshot pulito troppo corto per {symbol}/{timeframe}")
    if clean != candles:
        bt._save_snapshot(symbol, timeframe, clean)
        bt._REAL_CACHE.pop((symbol, timeframe), None)


def _quality(candles, base_minutes):
    times = [datetime.fromisoformat(bar["time"]) for bar in candles]
    aligned = sum(
        1 for dt in times
        if dt.minute % base_minutes == 0 and dt.second == 0)
    return {
        "bars": len(candles),
        "first_bar": candles[0]["time"],
        "last_bar": candles[-1]["time"],
        "coverage_days": round((times[-1] - times[0]).total_seconds() / 86400, 2),
        "duplicate_timestamps": len(times) - len(set(times)),
        "misaligned_timestamps": len(times) - aligned,
        "zero_range_rows": sum(1 for bar in candles if bar["high"] == bar["low"]),
        "invalid_ohlc_rows": sum(
            1 for bar in candles
            if (bar["high"] < max(bar["open"], bar["close"])
                or bar["low"] > min(bar["open"], bar["close"])
                or bar["high"] < bar["low"])),
    }


def _compact(run):
    return {"metrics": run["metrics"], "funnel": run["funnel"]}


def _assessment(folds, minimum_trades):
    metrics = [fold["metrics"] for fold in folds]
    total = sum(row["trades"] for row in metrics)
    active = sum(row["trades"] >= 3 for row in metrics)
    positive = sum(
        row["trades"] >= 3
        and (row["profit_factor"] or 0.0) > 1.0
        and row["expectancy_r"] > 0.0
        for row in metrics)
    weighted = (
        sum(row["expectancy_r"] * row["trades"] for row in metrics) / total
        if total else 0.0)
    exps = [row["expectancy_r"] for row in metrics if row["trades"]]
    instability = statistics.pstdev(exps) if len(exps) > 1 else 1.0
    eligible = (
        total >= minimum_trades and active >= 3
        and positive >= 2 and weighted > 0.05)
    score = positive * 2.0 + weighted * math.sqrt(max(total, 1)) - 0.35 * instability
    return {
        "total_trades": total,
        "active_folds": active,
        "positive_folds": positive,
        "weighted_expectancy_r": round(weighted, 6),
        "instability": round(instability, 6),
        "eligible": eligible,
        "score": round(score, 6),
    }


def run_low_tf():
    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2",
        "symbol": "XAUUSD",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "development_folds": DEV_FOLDS,
        "sealed_final_fold": FINAL_FOLD,
        "scopes": {},
        "limitations": [
            "M15 snapshot is capped at 2500 bars and covers about five weeks",
            "M5 snapshot is capped at 2500 bars and covers about two weeks",
            "these runs are low-TF execution diagnostics, not long-horizon promotion evidence",
        ],
    }
    for scope_name, scope in SCOPES.items():
        _clean_frozen_snapshot(
            "XAUUSD", scope["timeframe"], scope["base_minutes"])
        candles, source = bt._fetch_real(
            "XAUUSD", scope["timeframe"], require_real=True)
        configs = variant_configs(
            base_minutes=scope["base_minutes"],
            setup_minutes=scope["setup_minutes"],
        )
        rows = []
        full_rows = []
        for variant, config in configs.items():
            full_rows.append({
                "variant": variant,
                "run": _compact(_run(
                    scope, config, rr=2.0, risk_pct=1.0, costs=RETAIL)),
            })
            folds = [
                _compact(_run(
                    scope, config, rr=2.0, risk_pct=1.0,
                    bar_range=fold, costs=RETAIL))
                for fold in DEV_FOLDS
            ]
            rows.append({
                "variant": variant,
                "config": config.__dict__,
                "folds": folds,
                "assessment": _assessment(
                    folds, scope["minimum_development_trades"]),
            })
        rows.sort(key=lambda row: (
            row["assessment"]["eligible"],
            row["assessment"]["positive_folds"],
            row["assessment"]["score"],
            row["assessment"]["total_trades"],
        ), reverse=True)
        eligible = [row for row in rows if row["assessment"]["eligible"]]
        scope_out = {
            "description": scope["description"],
            "dataset": {
                "source": source,
                "quality": _quality(candles, scope["base_minutes"]),
            },
            "legacy_full_sample_reference": _legacy(scope),
            "full_sample_rr2_risk1": full_rows,
            "development": rows,
            "eligible_variants": len(eligible),
        }
        if not eligible:
            scope_out["verdict"] = "FAIL_OR_INSUFFICIENT_DEVELOPMENT"
            artifact["scopes"][scope_name] = scope_out
            continue

        selected = eligible[0]
        config = configs[selected["variant"]]
        final = _run(
            scope, config, rr=2.0, risk_pct=1.0,
            bar_range=FINAL_FOLD, costs=RETAIL)
        stress = _run(
            scope, config, rr=2.0, risk_pct=1.0,
            bar_range=FINAL_FOLD, costs=STRESS)
        fm, sm = final["metrics"], stress["metrics"]
        passed = (
            fm["trades"] >= scope["minimum_final_trades"]
            and (fm["profit_factor"] or 0.0) > 1.0
            and fm["expectancy_r"] > 0.0
            and (sm["profit_factor"] or 0.0) > 1.0
            and sm["expectancy_r"] > 0.0
        )
        scope_out.update({
            "selected_development": selected,
            "final_test": _compact(final),
            "final_stress": _compact(stress),
            "verdict": "PASS_PRELIMINARY_LOW_TF" if passed else "FAIL_FINAL_LOW_TF",
        })
        risk5 = _run(scope, config, rr=2.0, risk_pct=5.0, costs=RETAIL)
        scope_out[
            "risk5_full_after_final" if passed
            else "risk5_full_not_promotion"
        ] = _compact(risk5)
        artifact["scopes"][scope_name] = scope_out
    return artifact


def main():
    artifact = run_low_tf()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "verdicts": {
            name: scope["verdict"] for name, scope in artifact["scopes"].items()
        },
    }, indent=2))


if __name__ == "__main__":
    main()
