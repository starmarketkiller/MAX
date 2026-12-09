#!/usr/bin/env python3
"""Train-only source-consistent tuning for Malaysian SNR V2 on H4 -> H1.

Only parameters visible in the supplied drawings are varied: precision of the
close/open line, wick rejection quality, impulse strength, prior structure and
pullback tolerance.  No EMA, oscillator, arbitrary session or score gate is
introduced to rescue the result.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timezone
from itertools import product
import json
import math
import os
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import MalaysianSNRV2Config
from research_scripts.malaysian_snr_v2_backtest import (
    RETAIL,
    RANGES,
    STRESS,
    SYMBOL,
    _run,
)


OUT_PATH = "server/data_cache/malaysian_snr_v2_tuning_v1.json"
SCOPE = {
    "timeframe": "1h", "base_minutes": 60, "setup_minutes": 240,
    "minimum_train_trades": 12, "minimum_validation_trades": 6,
    "description": "H4 setup -> H1 execution; train-only tuning",
}


def _candidate_grid():
    common = MalaysianSNRV2Config(base_minutes=60, setup_minutes=240)

    for line, wick, lookback, pullback in product(
            (0.005, 0.015, 0.030),
            (0.10, 0.18, 0.25),
            (3, 5, 8),
            (0.05, 0.10)):
        cfg = replace(
            common,
            entry_family="classic",
            confirmation="breakout_pullback",
            line_buffer_atr=line,
            wick_fraction=wick,
            structure_lookback=lookback,
            pullback_tolerance_atr=pullback,
        )
        yield "classic_confirmed", cfg

    for family_mode, momentum, body_fraction, line, wick in product(
            ("direct", "breakout_pullback"),
            (0.50, 0.80, 1.10),
            (0.45, 0.60),
            (0.005, 0.020, 0.040),
            (0.10, 0.20)):
        cfg = replace(
            common,
            entry_family="gap",
            confirmation=family_mode,
            momentum_atr=momentum,
            momentum_body_fraction=body_fraction,
            line_buffer_atr=line,
            wick_fraction=wick,
            structure_lookback=5,
            pullback_tolerance_atr=0.08,
        )
        yield f"gap_{'direct' if family_mode == 'direct' else 'confirmed'}", cfg


def _compact(run):
    return {
        "metrics": run["metrics"],
        "funnel": run["funnel"],
        "rr": run["rr"],
        "risk_pct": run["risk_pct"],
    }


def _robust_score(metrics):
    trades = metrics["trades"]
    expectancy = metrics["expectancy_r"]
    pf = metrics["profit_factor"] or 0.0
    # Rewards repeatable positive R while penalising tiny samples.  This score
    # is only used on TRAIN and has no standalone financial meaning.
    return expectancy * math.sqrt(max(trades, 0)) + 0.05 * min(pf, 4.0)


def _eligible(metrics):
    return (
        metrics["trades"] >= SCOPE["minimum_train_trades"]
        and (metrics["profit_factor"] or 0.0) > 1.10
        and metrics["expectancy_r"] > 0.05
        and metrics["max_dd_pct"] < 15.0
    )


def _validation_failures(run):
    metrics = run["metrics"]
    failures = []
    if metrics["trades"] < SCOPE["minimum_validation_trades"]:
        failures.append("insufficient_validation_sample")
    if (metrics["profit_factor"] or 0.0) <= 1.0:
        failures.append("validation_profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("validation_expectancy")
    return failures


def run_tuning():
    rows = []
    seen = set()
    for family, config in _candidate_grid():
        frozen = tuple(sorted(asdict(config).items()))
        if frozen in seen:
            continue
        seen.add(frozen)
        run = _run(
            SCOPE, config, rr=2.0, risk_pct=1.0,
            bar_range=RANGES["train"], costs=RETAIL)
        metrics = run["metrics"]
        rows.append({
            "family": family,
            "config": asdict(config),
            "run": _compact(run),
            "eligible": _eligible(metrics),
            "robust_score": round(_robust_score(metrics), 6),
        })
    rows.sort(key=lambda row: (
        row["eligible"], row["robust_score"],
        row["run"]["metrics"]["trades"]), reverse=True)

    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2",
        "symbol": SYMBOL,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "train_range": RANGES["train"],
        "candidates_tested": len(rows),
        "eligible_train_candidates": sum(row["eligible"] for row in rows),
        "top_train": rows[:20],
        "search_dimensions": {
            "classic_confirmed": {
                "line_buffer_atr": [0.005, 0.015, 0.030],
                "wick_fraction": [0.10, 0.18, 0.25],
                "structure_lookback": [3, 5, 8],
                "pullback_tolerance_atr": [0.05, 0.10],
            },
            "gap_direct_and_confirmed": {
                "momentum_atr": [0.50, 0.80, 1.10],
                "momentum_body_fraction": [0.45, 0.60],
                "line_buffer_atr": [0.005, 0.020, 0.040],
                "wick_fraction": [0.10, 0.20],
            },
        },
    }

    eligible = [row for row in rows if row["eligible"]]
    if not eligible:
        artifact["verdict"] = "FAIL_TRAIN_GRID"
        return artifact

    winner = eligible[0]
    config = MalaysianSNRV2Config(**winner["config"])
    management = []
    for rr in (1.5, 2.0, 2.5, 3.0, 4.0):
        run = _run(
            SCOPE, config, rr=rr, risk_pct=1.0,
            bar_range=RANGES["train"], costs=RETAIL)
        management.append({
            "rr": rr,
            "run": _compact(run),
            "robust_score": round(_robust_score(run["metrics"]), 6),
        })
    management.sort(key=lambda row: row["robust_score"], reverse=True)
    selected_rr = management[0]["rr"]
    validation = _run(
        SCOPE, config, rr=selected_rr, risk_pct=1.0,
        bar_range=RANGES["validation"], costs=RETAIL)
    failures = _validation_failures(validation)
    artifact.update({
        "selected_train": winner,
        "management_train": management,
        "selected_rr_train": selected_rr,
        "validation": _compact(validation),
        "validation_failures": failures,
    })
    if failures:
        artifact["verdict"] = "FAIL_VALIDATION"
        artifact["risk5_full_sample_not_promotion"] = _compact(_run(
            SCOPE, config, rr=selected_rr, risk_pct=5.0, costs=RETAIL))
        return artifact

    test = _run(
        SCOPE, config, rr=selected_rr, risk_pct=1.0,
        bar_range=RANGES["test"], costs=RETAIL)
    stress = _run(
        SCOPE, config, rr=selected_rr, risk_pct=1.0,
        bar_range=RANGES["test"], costs=STRESS)
    artifact["test"] = _compact(test)
    artifact["stress_test"] = _compact(stress)
    passed = (
        test["metrics"]["trades"] >= SCOPE["minimum_validation_trades"]
        and (test["metrics"]["profit_factor"] or 0.0) > 1.0
        and test["metrics"]["expectancy_r"] > 0.0
        and (stress["metrics"]["profit_factor"] or 0.0) > 1.0
        and stress["metrics"]["expectancy_r"] > 0.0
    )
    artifact["verdict"] = "PASS_RESEARCH_GATE" if passed else "FAIL_TEST_OR_STRESS"
    artifact["risk5_full_sample_after_validation"] = _compact(_run(
        SCOPE, config, rr=selected_rr, risk_pct=5.0, costs=RETAIL))
    return artifact


def main():
    artifact = run_tuning()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "candidates_tested": artifact["candidates_tested"],
        "eligible_train_candidates": artifact["eligible_train_candidates"],
        "verdict": artifact["verdict"],
    }, indent=2))


if __name__ == "__main__":
    main()
