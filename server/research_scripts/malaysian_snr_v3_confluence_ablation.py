#!/usr/bin/env python3
"""Pre-registered visual-source confluence ablation on H1 -> M15.

The four variants are fixed before running:

* Marriage strict/loose: body trendline intersects the original SNR touch;
* QMX strict/loose: QM break/retest + body trendline/QML crossing + engulfing.

The current final dates have already been inspected in V2.  Their results are
replay diagnostics only; true validation requires the new 12-month dataset.
"""

from __future__ import annotations

from dataclasses import replace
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
OUT_PATH = "server/data_cache/malaysian_snr_v3_confluence_ablation_v1.json"
SCOPE = SCOPES["h1_setup_m15_execution"]

ABLATIONS = {
    "baseline_qml": {
        "confluence_mode": "none",
    },
    "marriage_strict": {
        "confluence_mode": "marriage",
        "trendline_kind": "directional",
        "trendline_spacing_tolerance": 0.50,
        "trendline_price_tolerance_atr": 0.15,
    },
    "marriage_loose": {
        "confluence_mode": "marriage",
        "trendline_kind": "any",
        "trendline_spacing_tolerance": 1.00,
        "trendline_price_tolerance_atr": 0.30,
    },
    "qmx_strict": {
        "confluence_mode": "qmx",
        "trendline_kind": "directional",
        "trendline_spacing_tolerance": 0.50,
        "trendline_price_tolerance_atr": 0.15,
    },
    "qmx_loose": {
        "confluence_mode": "qmx",
        "trendline_kind": "any",
        "trendline_spacing_tolerance": 1.00,
        "trendline_price_tolerance_atr": 0.30,
    },
}


def _compact(run):
    metrics = run["metrics"]
    funnel = run["funnel"]
    return {
        "metrics": metrics,
        "funnel": {
            key: funnel.get(key, 0) for key in (
                "ZONE_CREATED", "TOUCH_EPISODE", "CONFIRM_ARMED",
                "STRUCTURE_BREAK", "QML_CONFIRMED",
                "PULLBACK_CONFIRMED", "SIGNAL",
                "MARRIAGE_FILTERED", "MARRIAGE_CONFLUENCE",
                "QMX_FILTERED", "QMX_CONFLUENCE",
            )
        },
    }


def run_ablation():
    with open(TUNING_PATH, encoding="utf-8") as handle:
        tuning = json.load(handle)
    base = MalaysianSNRV2Config(
        **tuning["selected_development"]["config"])
    rr = float(tuning["selected_rr"])
    rows = []
    for name, overrides in ABLATIONS.items():
        config = replace(base, **overrides)
        folds = [
            _compact(_run(
                SCOPE, config, rr=rr, risk_pct=1.0,
                bar_range=fold, costs=bt.COST_PRESETS["ecn"]))
            for fold in DEV_FOLDS
        ]
        rows.append({
            "variant": name,
            "config": config.config_dict()
            if hasattr(config, "config_dict") else config.__dict__,
            "development_folds_ecn": folds,
            "assessment": _assessment(folds, minimum=8),
            "full_sample": {
                cost_name: _compact(_run(
                    SCOPE, config, rr=rr, risk_pct=1.0, costs=costs))
                for cost_name, costs in (
                    ("none", bt.COST_PRESETS["none"]),
                    ("ecn", bt.COST_PRESETS["ecn"]),
                    ("retail", bt.COST_PRESETS["retail_standard"]),
                )
            },
            "opened_final_replay": {
                cost_name: _compact(_run(
                    SCOPE, config, rr=rr, risk_pct=1.0,
                    bar_range=FINAL_FOLD, costs=costs))
                for cost_name, costs in (
                    ("ecn", bt.COST_PRESETS["ecn"]),
                    ("retail", bt.COST_PRESETS["retail_standard"]),
                )
            },
        })
    rows.sort(key=lambda row: (
        row["assessment"]["eligible"],
        row["assessment"]["positive_folds"],
        row["assessment"]["score"],
        row["assessment"]["total_trades"],
    ), reverse=True)
    return {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V3_CONFLUENCE",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": dict(SCOPE),
        "fixed_base_config": base.__dict__,
        "fixed_rr": rr,
        "pre_registered_ablation_names": list(ABLATIONS),
        "rows": rows,
        "verdict": "DIAGNOSTIC_PENDING_NEW_12M_HOLDOUT",
        "validation_warning": (
            "the existing final dates were opened during V2 and cannot "
            "validate the V3 confluence choice"
        ),
    }


def main():
    artifact = run_ablation()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "verdict": artifact["verdict"],
        "ranking": [{
            "variant": row["variant"],
            "assessment": row["assessment"],
            "full_ecn": row["full_sample"]["ecn"],
            "opened_final_ecn": row["opened_final_replay"]["ecn"],
        } for row in artifact["rows"]],
    }, indent=2))


if __name__ == "__main__":
    main()
