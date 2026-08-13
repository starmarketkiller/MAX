#!/usr/bin/env python3
"""Separate naked low-TF edge from execution friction for Malaysian SNR V2."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import variant_configs
from research_scripts.malaysian_snr_v2_backtest import _run
from research_scripts.malaysian_snr_v2_low_tf import SCOPES


OUT_PATH = "server/data_cache/malaysian_snr_v2_low_tf_costs_v1.json"
COSTS = {
    "none": bt.COST_PRESETS["none"],
    "ecn": bt.COST_PRESETS["ecn"],
    "retail": bt.COST_PRESETS["retail_standard"],
    "stress": bt.COST_PRESETS["stress"],
}


def run_costs():
    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V2",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scopes": {},
    }
    for scope_name, scope in SCOPES.items():
        configs = variant_configs(
            base_minutes=scope["base_minutes"],
            setup_minutes=scope["setup_minutes"],
        )
        rows = []
        for variant, config in configs.items():
            row = {"variant": variant, "runs": {}}
            for cost_name, costs in COSTS.items():
                result = _run(
                    scope, config, rr=2.0, risk_pct=1.0, costs=costs)
                row["runs"][cost_name] = {
                    "metrics": result["metrics"],
                    "funnel": result["funnel"],
                }
            rows.append(row)
        artifact["scopes"][scope_name] = {
            "description": scope["description"],
            "rows": rows,
        }
    return artifact


def main():
    artifact = run_costs()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({"output": OUT_PATH}, indent=2))


if __name__ == "__main__":
    main()
