#!/usr/bin/env python3
"""Execution-only ablation for the selected H1 -> M15 setup.

The Malaysian SNR geometry remains fixed.  Only maximum holding time and
opposite-signal flipping are varied to measure how many otherwise valid
signals are blocked by an existing position.  The final window has already
been inspected elsewhere, so its replay here is diagnostic, not independent
promotion evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import MalaysianSNRV2Config
from research_scripts.malaysian_snr_v2_backtest import _run
from research_scripts.malaysian_snr_v2_low_tf import DEV_FOLDS, FINAL_FOLD, SCOPES
from research_scripts.malaysian_snr_v2_m15_tuning import _assessment


TUNING_PATH = "server/data_cache/malaysian_snr_v2_m15_tuning_v1.json"
OUT_PATH = "server/data_cache/malaysian_snr_v2_m15_execution_ablation_v1.json"
SCOPE = SCOPES["h1_setup_m15_execution"]


def _compact(run):
    metrics = run["metrics"]
    signals = int(run["funnel"].get("SIGNAL", 0))
    return {
        "metrics": metrics,
        "signal_events": signals,
        "signals_not_opened_as_new_trades_upper_bound": max(
            0, signals - int(metrics["trades"])),
    }


def run_ablation():
    with open(TUNING_PATH, encoding="utf-8") as handle:
        tuning = json.load(handle)
    config = MalaysianSNRV2Config(
        **tuning["selected_development"]["config"])
    rr = float(tuning["selected_rr"])
    rows = []
    for max_hold in (12, 24, 48):
        for allow_flip in (False, True):
            folds = [
                _compact(_run(
                    SCOPE, config, rr=rr, risk_pct=1.0,
                    bar_range=fold, costs=bt.COST_PRESETS["ecn"],
                    max_hold=max_hold, allow_flip=allow_flip))
                for fold in DEV_FOLDS
            ]
            rows.append({
                "max_hold_bars": max_hold,
                "max_hold_hours": max_hold * 0.25,
                "allow_opposite_signal_flip": allow_flip,
                "development_folds_ecn": folds,
                "assessment": _assessment(folds, minimum=16),
                "full_sample_ecn": _compact(_run(
                    SCOPE, config, rr=rr, risk_pct=1.0,
                    costs=bt.COST_PRESETS["ecn"],
                    max_hold=max_hold, allow_flip=allow_flip)),
            })
    rows.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["score"],
        row["assessment"]["total_trades"],
    ), reverse=True)
    selected = rows[0]
    final_ecn = _compact(_run(
        SCOPE, config, rr=rr, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=bt.COST_PRESETS["ecn"],
        max_hold=selected["max_hold_bars"],
        allow_flip=selected["allow_opposite_signal_flip"]))
    final_retail = _compact(_run(
        SCOPE, config, rr=rr, risk_pct=1.0,
        bar_range=FINAL_FOLD, costs=bt.COST_PRESETS["retail_standard"],
        max_hold=selected["max_hold_bars"],
        allow_flip=selected["allow_opposite_signal_flip"]))
    fm = final_ecn["metrics"]
    return {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2_FLIP_CONFIRMED",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "fixed_config": tuning["selected_development"]["config"],
        "fixed_rr": rr,
        "development_rows": rows,
        "selected_on_development": {
            key: selected[key] for key in (
                "max_hold_bars", "max_hold_hours",
                "allow_opposite_signal_flip", "assessment")
        },
        "final_replay_ecn": final_ecn,
        "final_replay_retail": final_retail,
        "verdict": (
            "FINAL_REPLAY_POSITIVE_NEEDS_NEW_HOLDOUT"
            if (fm["trades"] >= 4 and (fm["profit_factor"] or 0) > 1
                and fm["expectancy_r"] > 0)
            else "EXECUTION_CHANGE_DOES_NOT_REPAIR_FINAL"
        ),
        "limitation": (
            "the final dates were already inspected before this execution "
            "ablation; they are not an untouched holdout"
        ),
    }


def main():
    artifact = run_ablation()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "selected": artifact["selected_on_development"],
        "final_ecn": artifact["final_replay_ecn"],
        "final_retail": artifact["final_replay_retail"],
        "verdict": artifact["verdict"],
        "development_ranking": [{
            "max_hold_bars": row["max_hold_bars"],
            "allow_flip": row["allow_opposite_signal_flip"],
            "assessment": row["assessment"],
            "full_sample_ecn": row["full_sample_ecn"],
        } for row in artifact["development_rows"]],
    }, indent=2))


if __name__ == "__main__":
    main()
