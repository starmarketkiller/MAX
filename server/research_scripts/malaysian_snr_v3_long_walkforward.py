#!/usr/bin/env python3
"""Sealed 2024 low-timeframe walk-forward for Malaysian SNR V3.

This runner intentionally refuses to start until the one-year bid/ask manifest
is complete and clean.  Candidate definitions and time splits are frozen in
this file before the dataset is consumed.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import statistics
import sys

sys.path.insert(0, "server")

import backtest as bt
from broker_feasibility import XAUUSD_HIGH_LEVERAGE_001, replay_trades
from research_scripts.malaysian_snr_v2 import (
    MalaysianSNRV2Config,
    MalaysianSNRV2Signal,
)


MANIFEST_PATH = "server/data_cache/dukascopy_low_tf_12m_manifest.json"
OUT_PATH = "server/data_cache/malaysian_snr_v3_long_walkforward_v1.json"
STRATEGY = "MALAYSIAN_SNR"
DEV_FOLDS = ((0.00, 0.20), (0.20, 0.40), (0.40, 0.60))
VALIDATION = (0.62, 0.80)  # 2% embargo after development
FINAL = (0.82, 1.00)       # 2% embargo after validation

SCOPES = {
    "h1_setup_m15_execution": {
        "timeframe": "15m", "data_timeframe": "5m",
        "base_minutes": 15, "setup_minutes": 60,
        "minimum_development_trades": 30,
        "minimum_validation_trades": 10,
        "minimum_final_trades": 10,
    },
    "m30_setup_m5_execution": {
        "timeframe": "5m", "data_timeframe": "5m",
        "base_minutes": 5, "setup_minutes": 30,
        "minimum_development_trades": 50,
        "minimum_validation_trades": 15,
        "minimum_final_trades": 15,
    },
    "m15_setup_m1_execution": {
        "timeframe": "1m", "data_timeframe": "1m",
        "base_minutes": 1, "setup_minutes": 15,
        "minimum_development_trades": 100,
        "minimum_validation_trades": 30,
        "minimum_final_trades": 30,
    },
}

# Historical Dukascopy spread at the fill + explicit round-trip commission.
# Commission values remain broker parameters, not claims about the user's
# future broker.  ECN is the base contract, stress widens all three frictions.
COSTS = {
    "ecn_dynamic": {
        "spread_field": "spread_open", "spread_multiplier": 1.0,
        "commission_per_lot": 7.0,
        "tick_size": 0.01, "tick_value_per_lot": 1.0,
        "slippage_price": 0.05,
    },
    "stress_dynamic": {
        "spread_field": "spread_open", "spread_multiplier": 1.5,
        "commission_per_lot": 10.0,
        "tick_size": 0.01, "tick_value_per_lot": 1.0,
        "slippage_price": 0.15,
    },
}

ABLATIONS = {
    "baseline_qml": {"confluence_mode": "none"},
    "marriage_strict": {
        "confluence_mode": "marriage", "trendline_kind": "directional",
        "trendline_spacing_tolerance": 0.50,
        "trendline_price_tolerance_atr": 0.15,
    },
    "marriage_loose": {
        "confluence_mode": "marriage", "trendline_kind": "any",
        "trendline_spacing_tolerance": 1.00,
        "trendline_price_tolerance_atr": 0.30,
    },
    "qmx_strict": {
        "confluence_mode": "qmx", "trendline_kind": "directional",
        "trendline_spacing_tolerance": 0.50,
        "trendline_price_tolerance_atr": 0.15,
    },
    "qmx_loose": {
        "confluence_mode": "qmx", "trendline_kind": "any",
        "trendline_spacing_tolerance": 1.00,
        "trendline_price_tolerance_atr": 0.30,
    },
}


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_manifest():
    if not os.path.exists(MANIFEST_PATH):
        raise RuntimeError(
            "12-month low-TF manifest missing; acquisition is not complete")
    with open(MANIFEST_PATH, encoding="utf-8") as handle:
        manifest = json.load(handle)
    if manifest.get("start_date") != "2024-01-03":
        raise RuntimeError("unexpected dataset start date")
    if manifest.get("end_date") != "2025-01-03":
        raise RuntimeError("unexpected dataset end date")
    if manifest.get("source") != "candles":
        raise RuntimeError("unexpected dataset source")
    for timeframe in ("1m", "5m"):
        info = manifest["datasets"][timeframe]
        if (info["duplicate_timestamps"] or
                info["invalid_or_unsorted_rows"] or
                info["misaligned_timestamps"]):
            raise RuntimeError(f"dataset quality failed for {timeframe}")
        if not os.path.exists(info["path"]):
            raise RuntimeError(f"dataset file missing for {timeframe}")
        minimum_rows = 300_000 if timeframe == "1m" else 60_000
        if int(info["rows"]) < minimum_rows:
            raise RuntimeError(f"dataset coverage too short for {timeframe}")
        if _sha256(info["path"]) != info["sha256"]:
            raise RuntimeError(f"dataset checksum mismatch for {timeframe}")
    return manifest


def _base_config(scope):
    return MalaysianSNRV2Config(
        base_minutes=scope["base_minutes"],
        setup_minutes=scope["setup_minutes"],
        entry_family="flip", confirmation="breakout_pullback",
        momentum_atr=0.8, momentum_body_fraction=0.55,
        line_buffer_atr=0.05, wick_fraction=0.05,
        structure_lookback=5, pullback_tolerance_atr=0.05,
        max_touches=3, max_age_setup_bars=120,
        confirmation_expiry_bars=20, stop_buffer_atr=0.30,
    )


def _summary(result):
    keys = (
        "data_source", "bars", "trades", "wins", "losses", "win_rate",
        "profit_factor", "expectancy_r", "return_pct", "final_equity",
        "max_dd_pct", "sharpe", "avg_loss_mfe_r", "near_miss_loss_pct",
    )
    return {key: result.get(key) for key in keys}


def _run(scope, data_path, config, costs, bar_range, risk_pct=1.0):
    engine = MalaysianSNRV2Signal(config)
    result = bt.run_backtest(
        symbol="XAUUSD", timeframe=scope["timeframe"], strategy=STRATEGY,
        start_equity=200.0, risk_pct=risk_pct,
        data_provider="csv", data_path=data_path,
        data_timeframe=scope["data_timeframe"],
        bar_range=bar_range, entry_mode="next_open",
        htf_filter=False, max_hold=48,
        signal_overrides={STRATEGY: engine.signal},
        sltp_overrides={STRATEGY: engine.sltp(2.0)},
        **costs,
    )
    return {
        "metrics": _summary(result),
        "funnel": dict(engine._stats or {}),
        "trades": result["trade_list"],
    }


def _assessment(folds, minimum):
    metrics = [row["metrics"] for row in folds]
    total = sum(row["trades"] for row in metrics)
    active = sum(row["trades"] >= 3 for row in metrics)
    positive = sum(
        row["trades"] >= 3
        and (row["profit_factor"] or 0.0) > 1.0
        and row["expectancy_r"] > 0.0 for row in metrics)
    weighted = (
        sum(row["expectancy_r"] * row["trades"] for row in metrics) / total
        if total else 0.0)
    values = [row["expectancy_r"] for row in metrics if row["trades"]]
    instability = statistics.pstdev(values) if len(values) > 1 else 1.0
    eligible = (
        total >= minimum and active == len(DEV_FOLDS)
        and positive >= 2 and weighted > 0.0)
    score = positive * 2.0 + weighted * math.sqrt(max(total, 1)) \
        - 0.35 * instability
    return {
        "total_trades": total,
        "active_folds": active,
        "positive_folds": positive,
        "weighted_expectancy_r": round(weighted, 6),
        "instability": round(instability, 6),
        "eligible": eligible,
        "score": round(score, 6),
    }


def _gate(run, minimum):
    metrics = run["metrics"]
    failures = []
    if metrics["trades"] < minimum:
        failures.append("insufficient_trades")
    if (metrics["profit_factor"] or 0.0) <= 1.0:
        failures.append("profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("expectancy")
    return failures


def run_walkforward():
    manifest = _load_manifest()
    artifact = {
        "schema_version": 1,
        "strategy": "MALAYSIAN_SNR_V3_CONFLUENCE",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "manifest": manifest,
        "development_folds": DEV_FOLDS,
        "validation": VALIDATION,
        "final": FINAL,
        "embargo_fraction": 0.02,
        "cost_contracts": COSTS,
        "pre_registered_ablation_names": list(ABLATIONS),
        "scopes": {},
    }
    for scope_name, scope in SCOPES.items():
        data_path = manifest["datasets"][scope["data_timeframe"]]["path"]
        base = _base_config(scope)
        candidates = []
        for variant, overrides in ABLATIONS.items():
            config = replace(base, **overrides)
            folds = [
                _run(scope, data_path, config, COSTS["ecn_dynamic"], fold)
                for fold in DEV_FOLDS
            ]
            candidates.append({
                "variant": variant,
                "config": asdict(config),
                "development": folds,
                "assessment": _assessment(
                    folds, scope["minimum_development_trades"]),
            })
        candidates.sort(key=lambda row: (
            row["assessment"]["eligible"],
            row["assessment"]["positive_folds"],
            row["assessment"]["score"],
            row["assessment"]["total_trades"],
        ), reverse=True)
        eligible = [row for row in candidates if row["assessment"]["eligible"]]
        scope_out = {"development_ranking": candidates}
        if not eligible:
            scope_out["verdict"] = "FAIL_DEVELOPMENT"
            artifact["scopes"][scope_name] = scope_out
            continue

        selected = eligible[0]
        config = MalaysianSNRV2Config(**selected["config"])
        validation = {
            name: _run(scope, data_path, config, costs, VALIDATION)
            for name, costs in COSTS.items()
        }
        validation_failures = {
            name: _gate(run, scope["minimum_validation_trades"])
            for name, run in validation.items()
        }
        scope_out.update({
            "selected_development": selected,
            "validation": validation,
            "validation_failures": validation_failures,
        })
        if any(validation_failures.values()):
            scope_out["verdict"] = "FAIL_VALIDATION_FINAL_REMAINS_SEALED"
            artifact["scopes"][scope_name] = scope_out
            continue

        final = {
            name: _run(scope, data_path, config, costs, FINAL)
            for name, costs in COSTS.items()
        }
        final_failures = {
            name: _gate(run, scope["minimum_final_trades"])
            for name, run in final.items()
        }
        scope_out.update({
            "final": final,
            "final_failures": final_failures,
            "verdict": (
                "PASS_PRELIMINARY_LONG_LOW_TF"
                if not any(final_failures.values())
                else "FAIL_FINAL_LOW_TF"
            ),
        })
        if not any(final_failures.values()):
            risk5 = {
                name: _run(
                    scope, data_path, config, costs, FINAL, risk_pct=5.0)
                for name, costs in COSTS.items()
            }
            scope_out["risk5_final_only"] = risk5
            scope_out["broker_1_500_risk5_replay"] = {
                name: replay_trades(
                    run["trades"], XAUUSD_HIGH_LEVERAGE_001,
                    start_equity=200.0,
                    round_up_below_min=True,
                    max_trade_risk_pct=5.0,
                )
                for name, run in risk5.items()
            }
        artifact["scopes"][scope_name] = scope_out
    return artifact


def main():
    artifact = run_walkforward()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "verdicts": {
            name: scope["verdict"]
            for name, scope in artifact["scopes"].items()
        },
    }, indent=2))


if __name__ == "__main__":
    main()
