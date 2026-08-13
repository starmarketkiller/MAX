#!/usr/bin/env python3
"""Strict and descriptive backtest matrix for Malaysian SNR V2.

The frozen repository currently has enough data for two diagnostics:

* H4 -> H4: longer same-timeframe reaction proxy;
* H4 -> H1: shorter but genuinely multi-timeframe execution proxy.

The script never promotes a candidate from full-sample metrics.  Selection is
made on the first 60%, management on the same train window, validation on the
next 20%, and stress/test are opened only after validation passes.  A 5% risk
run is reported as a sizing diagnostic, not as evidence of edge.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import (
    MalaysianSNRV2Signal,
    variant_configs,
)


STRATEGY = "MALAYSIAN_SNR"
SYMBOL = "XAUUSD"
OUT_PATH = "server/data_cache/malaysian_snr_v2_backtest_v1.json"
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
RETAIL = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]

SCOPES = {
    "h4_same_tf_proxy": {
        "timeframe": "4h", "base_minutes": 240, "setup_minutes": 240,
        "minimum_train_trades": 20, "minimum_validation_trades": 8,
        "description": "longer H4 same-timeframe reaction proxy",
    },
    "h4_setup_h1_execution": {
        "timeframe": "1h", "base_minutes": 60, "setup_minutes": 240,
        "minimum_train_trades": 12, "minimum_validation_trades": 6,
        "description": "relative HTF/LTF proxy: H4 setup, H1 execution",
    },
}


def _summary(result):
    keys = (
        "data_source", "bars", "trades", "wins", "losses", "win_rate",
        "profit_factor", "expectancy_r", "return_pct", "final_equity",
        "max_dd_pct", "sharpe", "avg_loss_mfe_r", "near_miss_loss_pct",
    )
    return {key: result.get(key) for key in keys}


def _run(scope, config, *, rr=2.0, risk_pct=1.0, bar_range=None,
         costs=RETAIL, session_filter=None, max_hold=None, allow_flip=False):
    engine = MalaysianSNRV2Signal(config)
    result = bt.run_backtest(
        symbol=SYMBOL,
        timeframe=scope["timeframe"],
        strategy=STRATEGY,
        start_equity=200.0,
        risk_pct=risk_pct,
        require_real_data=True,
        bar_range=bar_range,
        entry_mode="next_open",
        htf_filter=False,
        session_filter=session_filter,
        max_hold=(
            48 if config.confirmation == "breakout_pullback" else 32
        ) if max_hold is None else int(max_hold),
        allow_flip=allow_flip,
        breakeven_r=0.0,
        trailing_atr=0.0,
        signal_overrides={STRATEGY: engine.signal},
        sltp_overrides={STRATEGY: engine.sltp(rr)},
        **costs,
    )
    return {
        "metrics": _summary(result),
        "funnel": dict(engine._stats or {}),
        "config": engine.config_dict(),
        "rr": rr,
        "risk_pct": risk_pct,
        "costs": dict(costs),
    }


def _legacy(scope, *, bar_range=None):
    result = bt.run_backtest(
        symbol=SYMBOL,
        timeframe=scope["timeframe"],
        strategy=STRATEGY,
        start_equity=200.0,
        risk_pct=1.0,
        require_real_data=True,
        bar_range=bar_range,
        entry_mode="next_open",
        htf_filter=False,
        atr_sl=1.5,
        atr_tp=3.0,
        max_hold=32,
        **RETAIL,
    )
    return _summary(result)


def _rank_key(row):
    metrics = row["run"]["metrics"]
    pf = metrics["profit_factor"] or 0.0
    return (metrics["expectancy_r"], pf, metrics["trades"])


def _train_eligible(row, scope):
    metrics = row["run"]["metrics"]
    return (
        metrics["trades"] >= scope["minimum_train_trades"]
        and (metrics["profit_factor"] or 0.0) > 1.0
        and metrics["expectancy_r"] > 0.0
    )


def _validation_failures(run, scope):
    metrics = run["metrics"]
    failures = []
    if metrics["trades"] < scope["minimum_validation_trades"]:
        failures.append("insufficient_validation_sample")
    if (metrics["profit_factor"] or 0.0) <= 1.0:
        failures.append("validation_profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("validation_expectancy")
    return failures


def _quality(candles):
    times = [datetime.fromisoformat(bar["time"]) for bar in candles]
    return {
        "bars": len(candles),
        "first_bar": candles[0]["time"],
        "last_bar": candles[-1]["time"],
        "coverage_days": round((times[-1] - times[0]).total_seconds() / 86400, 1),
        "duplicate_timestamps": len(times) - len(set(times)),
        "invalid_ohlc_rows": sum(
            1 for bar in candles
            if (bar["high"] < max(bar["open"], bar["close"])
                or bar["low"] > min(bar["open"], bar["close"])
                or bar["high"] < bar["low"])),
        "zero_range_rows": sum(1 for bar in candles if bar["high"] == bar["low"]),
    }


def run_matrix():
    artifact = {
        "schema_version": 1,
        "strategy": STRATEGY,
        "symbol": SYMBOL,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_contract": {
            "families": ["classic", "gap", "flip"],
            "entry_modes": ["direct", "breakout_pullback"],
            "fill": "next bar open after closed-bar signal",
            "same_bar_ordering": "adverse-first in backtest engine",
            "external_ema_gate": False,
        },
        "scopes": {},
        "limitations": [
            "no long frozen M15 snapshot is currently available",
            "the H1 frozen snapshot covers only a few months",
            "the H4 same-timeframe scope cannot resolve the illustrated LTF sequence",
            "spot OHLC does not include broker tick spread, swap or executable commission",
            "QML/QMX trendline confluence is not a hard gate in V2 phase 1",
        ],
    }

    for scope_name, scope in SCOPES.items():
        candles, source = bt._fetch_real(
            SYMBOL, scope["timeframe"], require_real=True)
        configs = variant_configs(
            base_minutes=scope["base_minutes"],
            setup_minutes=scope["setup_minutes"],
        )
        scope_out = {
            "description": scope["description"],
            "dataset": {"source": source, "quality": _quality(candles)},
            "legacy_full_sample_reference": _legacy(scope),
            "descriptive_full_sample_rr2_risk1": [],
            "train_rr2_risk1": [],
        }
        for name, config in configs.items():
            full = _run(scope, config, rr=2.0, risk_pct=1.0)
            scope_out["descriptive_full_sample_rr2_risk1"].append({
                "variant": name, "run": full,
            })
            train = _run(
                scope, config, rr=2.0, risk_pct=1.0,
                bar_range=RANGES["train"])
            scope_out["train_rr2_risk1"].append({
                "variant": name, "run": train,
            })

        ranked = sorted(scope_out["train_rr2_risk1"], key=_rank_key, reverse=True)
        scope_out["train_ranking"] = [row["variant"] for row in ranked]
        eligible = [row for row in ranked if _train_eligible(row, scope)]
        if not eligible:
            scope_out["verdict"] = "FAIL_TRAIN_NO_POSITIVE_VARIANT_WITH_SAMPLE"
            if ranked:
                best = ranked[0]
                scope_out["risk5_diagnostic_not_promotion"] = {
                    "variant": best["variant"],
                    "reason": "best train-ranked variant; train gate not passed",
                    "run": _run(
                        scope, configs[best["variant"]], rr=2.0,
                        risk_pct=5.0),
                }
            artifact["scopes"][scope_name] = scope_out
            continue

        selected = eligible[0]["variant"]
        management = []
        for rr in (1.5, 2.0, 3.0, 4.0):
            management.append({
                "rr": rr,
                "run": _run(
                    scope, configs[selected], rr=rr, risk_pct=1.0,
                    bar_range=RANGES["train"]),
            })
        management.sort(key=lambda row: _rank_key({"run": row["run"]}), reverse=True)
        selected_rr = management[0]["rr"]
        validation = _run(
            scope, configs[selected], rr=selected_rr, risk_pct=1.0,
            bar_range=RANGES["validation"])
        failures = _validation_failures(validation, scope)
        scope_out.update({
            "selected_on_train_only": selected,
            "management_train_only": management,
            "selected_rr_on_train_only": selected_rr,
            "validation": validation,
            "validation_failures": failures,
        })
        if failures:
            scope_out["verdict"] = "FAIL_VALIDATION"
            scope_out["risk5_diagnostic_not_promotion"] = {
                "variant": selected,
                "rr": selected_rr,
                "reason": "train winner failed validation",
                "run": _run(
                    scope, configs[selected], rr=selected_rr,
                    risk_pct=5.0),
            }
            artifact["scopes"][scope_name] = scope_out
            continue

        test = _run(
            scope, configs[selected], rr=selected_rr, risk_pct=1.0,
            bar_range=RANGES["test"])
        stress = _run(
            scope, configs[selected], rr=selected_rr, risk_pct=1.0,
            bar_range=RANGES["test"], costs=STRESS)
        scope_out["test"] = test
        scope_out["stress_test"] = stress
        scope_out["risk5_after_validation"] = _run(
            scope, configs[selected], rr=selected_rr, risk_pct=5.0)
        test_metrics = test["metrics"]
        stress_metrics = stress["metrics"]
        passed = (
            test_metrics["trades"] >= scope["minimum_validation_trades"]
            and (test_metrics["profit_factor"] or 0.0) > 1.0
            and test_metrics["expectancy_r"] > 0.0
            and (stress_metrics["profit_factor"] or 0.0) > 1.0
            and stress_metrics["expectancy_r"] > 0.0
        )
        scope_out["verdict"] = "PASS_RESEARCH_GATE" if passed else "FAIL_TEST_OR_STRESS"
        artifact["scopes"][scope_name] = scope_out

    return artifact


def main():
    artifact = run_matrix()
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
