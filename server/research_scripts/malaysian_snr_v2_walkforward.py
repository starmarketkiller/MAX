#!/usr/bin/env python3
"""Four-fold development selection plus one sealed final fold for MSNR V2."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
import statistics
import sys

sys.path.insert(0, "server")

from research_scripts.malaysian_snr_v2 import MalaysianSNRV2Config
from research_scripts.malaysian_snr_v2_backtest import RETAIL, STRESS, _run
from research_scripts.malaysian_snr_v2_tuning import SCOPE, _candidate_grid


OUT_PATH = "server/data_cache/malaysian_snr_v2_walkforward_v1.json"
DEV_FOLDS = (
    (0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8),
)
FINAL_FOLD = (0.8, 1.0)


def _compact(run):
    return {"metrics": run["metrics"], "funnel": run["funnel"]}


def _evaluate(folds):
    metrics = [fold["metrics"] for fold in folds]
    trades = [row["trades"] for row in metrics]
    total = sum(trades)
    active = sum(n >= 3 for n in trades)
    positive = sum(
        row["trades"] >= 3
        and (row["profit_factor"] or 0.0) > 1.0
        and row["expectancy_r"] > 0.0
        for row in metrics)
    weighted = (
        sum(row["expectancy_r"] * row["trades"] for row in metrics) / total
        if total else 0.0)
    active_exp = [row["expectancy_r"] for row in metrics if row["trades"]]
    instability = statistics.pstdev(active_exp) if len(active_exp) > 1 else 1.0
    eligible = (
        total >= 24 and active >= 3 and positive >= 2 and weighted > 0.05)
    score = positive * 2.0 + weighted * math.sqrt(max(total, 1)) - 0.35 * instability
    return {
        "total_trades": total,
        "active_folds": active,
        "positive_folds": positive,
        "weighted_expectancy_r": round(weighted, 6),
        "expectancy_instability": round(instability, 6),
        "eligible": eligible,
        "robust_score": round(score, 6),
    }


def run_walkforward():
    rows = []
    seen = set()
    for family, config in _candidate_grid():
        frozen = tuple(sorted(asdict(config).items()))
        if frozen in seen:
            continue
        seen.add(frozen)
        folds = []
        for fold in DEV_FOLDS:
            folds.append(_compact(_run(
                SCOPE, config, rr=2.0, risk_pct=1.0,
                bar_range=fold, costs=RETAIL)))
        assessment = _evaluate(folds)
        rows.append({
            "family": family,
            "config": asdict(config),
            "folds": folds,
            "assessment": assessment,
        })
    rows.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["robust_score"],
        row["assessment"]["total_trades"],
    ), reverse=True)

    eligible = [row for row in rows if row["assessment"]["eligible"]]
    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "development_folds": DEV_FOLDS,
        "sealed_final_fold": FINAL_FOLD,
        "candidates_tested": len(rows),
        "eligible_candidates": len(eligible),
        "top_development": rows[:20],
    }
    if not eligible:
        artifact["verdict"] = "FAIL_WALKFORWARD_DEVELOPMENT"
        return artifact

    selected = eligible[0]
    config = MalaysianSNRV2Config(**selected["config"])
    final = _run(
        SCOPE, config, rr=2.0, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=RETAIL)
    stress = _run(
        SCOPE, config, rr=2.0, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=STRESS)
    fm = final["metrics"]
    sm = stress["metrics"]
    passed = (
        fm["trades"] >= 5
        and (fm["profit_factor"] or 0.0) > 1.0
        and fm["expectancy_r"] > 0.0
        and (sm["profit_factor"] or 0.0) > 1.0
        and sm["expectancy_r"] > 0.0
    )
    artifact.update({
        "selected_development": selected,
        "final_test": _compact(final),
        "final_stress": _compact(stress),
        "verdict": "PASS_PRELIMINARY_WALKFORWARD" if passed else "FAIL_FINAL_FOLD",
    })
    risk5 = _run(SCOPE, config, rr=2.0, risk_pct=5.0, costs=RETAIL)
    artifact[
        "risk5_full_sample_after_final" if passed
        else "risk5_full_sample_not_promotion"
    ] = _compact(risk5)
    return artifact


def main():
    artifact = run_walkforward()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "candidates_tested": artifact["candidates_tested"],
        "eligible_candidates": artifact["eligible_candidates"],
        "verdict": artifact["verdict"],
    }, indent=2))


if __name__ == "__main__":
    main()
