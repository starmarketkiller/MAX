#!/usr/bin/env python3
"""Source-consistent H1 -> M15 tuning focused on confirmed flipped SNR."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timezone
from itertools import product
import json
import math
import os
import statistics
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import MalaysianSNRV2Config
from research_scripts.malaysian_snr_v2_backtest import _run
from research_scripts.malaysian_snr_v2_low_tf import DEV_FOLDS, FINAL_FOLD, SCOPES


OUT_PATH = "server/data_cache/malaysian_snr_v2_m15_tuning_v1.json"
SCOPE = SCOPES["h1_setup_m15_execution"]
ECN = bt.COST_PRESETS["ecn"]
RETAIL = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
SESSION_VARIANTS = {
    "all": None,
    "london_overlap": {"LONDON", "OVERLAP"},
    "overlap_ny": {"OVERLAP", "NY"},
    "london_overlap_ny": {"LONDON", "OVERLAP", "NY"},
}


def _geometry_grid():
    base = MalaysianSNRV2Config(
        base_minutes=15,
        setup_minutes=60,
        entry_family="flip",
        confirmation="breakout_pullback",
    )
    for line, wick, lookback, pullback, stop in product(
            (0.010, 0.030, 0.050),
            (0.05, 0.10, 0.18),
            (3, 5, 8),
            (0.05, 0.10),
            (0.10, 0.20, 0.30)):
        yield replace(
            base,
            line_buffer_atr=line,
            wick_fraction=wick,
            structure_lookback=lookback,
            pullback_tolerance_atr=pullback,
            stop_buffer_atr=stop,
        )


def _compact(run):
    return {"metrics": run["metrics"], "funnel": run["funnel"]}


def _assessment(folds, minimum=20):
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
    values = [row["expectancy_r"] for row in metrics if row["trades"]]
    instability = statistics.pstdev(values) if len(values) > 1 else 1.0
    eligible = total >= minimum and active >= 3 and positive >= 2 and weighted > 0.03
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


def _fold_runs(config, session_filter=None, rr=2.0):
    return [
        _compact(_run(
            SCOPE, config, rr=rr, risk_pct=1.0,
            bar_range=fold, costs=ECN,
            session_filter=session_filter))
        for fold in DEV_FOLDS
    ]


def run_tuning():
    geometry_rows = []
    for config in _geometry_grid():
        folds = _fold_runs(config)
        geometry_rows.append({
            "config": asdict(config),
            "folds": folds,
            "assessment": _assessment(folds),
        })
    geometry_rows.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["score"],
        row["assessment"]["total_trades"],
    ), reverse=True)

    session_rows = []
    for rank, geometry in enumerate(geometry_rows[:10], 1):
        config = MalaysianSNRV2Config(**geometry["config"])
        for session_name, session_filter in SESSION_VARIANTS.items():
            folds = _fold_runs(config, session_filter=session_filter)
            session_rows.append({
                "geometry_rank": rank,
                "session": session_name,
                "config": asdict(config),
                "folds": folds,
                "assessment": _assessment(folds, minimum=16),
            })
    session_rows.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["score"],
        row["assessment"]["total_trades"],
    ), reverse=True)

    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2_FLIP_CONFIRMED",
        "scope": dict(SCOPE),
        "cost_model_for_selection": "ecn",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "geometry_candidates": len(geometry_rows),
        "eligible_geometry_candidates": sum(
            row["assessment"]["eligible"] for row in geometry_rows),
        "top_geometry": geometry_rows[:20],
        "session_candidates": len(session_rows),
        "eligible_session_candidates": sum(
            row["assessment"]["eligible"] for row in session_rows),
        "top_session": session_rows[:20],
        "development_folds": DEV_FOLDS,
        "sealed_final_fold": FINAL_FOLD,
    }
    eligible = [row for row in session_rows if row["assessment"]["eligible"]]
    if not eligible:
        artifact["verdict"] = "FAIL_M15_DEVELOPMENT"
        return artifact

    selected = eligible[0]
    config = MalaysianSNRV2Config(**selected["config"])
    session_filter = SESSION_VARIANTS[selected["session"]]
    management = []
    for rr in (1.5, 2.0, 2.5, 3.0):
        folds = _fold_runs(config, session_filter=session_filter, rr=rr)
        management.append({
            "rr": rr,
            "folds": folds,
            "assessment": _assessment(folds, minimum=16),
        })
    management.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["score"],
    ), reverse=True)
    rr = management[0]["rr"]
    final_ecn = _run(
        SCOPE, config, rr=rr, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=ECN,
        session_filter=session_filter)
    final_retail = _run(
        SCOPE, config, rr=rr, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=RETAIL,
        session_filter=session_filter)
    final_stress = _run(
        SCOPE, config, rr=rr, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=STRESS,
        session_filter=session_filter)
    fm = final_ecn["metrics"]
    passed = (
        fm["trades"] >= 4
        and (fm["profit_factor"] or 0.0) > 1.0
        and fm["expectancy_r"] > 0.0)
    artifact.update({
        "selected_development": selected,
        "management_development": management,
        "selected_rr": rr,
        "final_ecn": _compact(final_ecn),
        "final_retail": _compact(final_retail),
        "final_stress": _compact(final_stress),
        "verdict": "PASS_PRELIMINARY_M15_ECN" if passed else "FAIL_M15_FINAL",
    })
    risk5 = _run(
        SCOPE, config, rr=rr, risk_pct=5.0,
        costs=ECN, session_filter=session_filter)
    artifact[
        "risk5_full_after_final" if passed
        else "risk5_full_not_promotion"
    ] = _compact(risk5)
    return artifact


def main():
    artifact = run_tuning()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "geometry_candidates": artifact["geometry_candidates"],
        "eligible_geometry": artifact["eligible_geometry_candidates"],
        "eligible_sessions": artifact["eligible_session_candidates"],
        "verdict": artifact["verdict"],
    }, indent=2))


if __name__ == "__main__":
    main()
