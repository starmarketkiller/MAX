#!/usr/bin/env python3
"""Audit staged D1 di OB_MIT nel percorso base InpNXR_Enable=false."""
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import order_block_potential_audit as ob
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/ob_mit_potential_audit_v1.json"
STRATEGY = "OB_MIT"
TIMEFRAME = "1d"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = dict(ob.SOURCES)
SOURCES.update({
    "compiled_hook_contract": "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh",
    "base_wrapper_contract": "MQL5/Include/NEXUS_v1/NXS_Strategies_SMC.mqh",
})

# Il segnale base e' lo stesso core causale di ORDER_BLOCK. Le forme erano gia'
# congelate prima del TRAIN della famiglia; OB_MIT verifica se il suo profilo di
# gestione distinto cambia l'esito, senza riaprire lo spazio di ricerca.
SIGNAL_VARIANTS = dict(ob.SIGNAL_VARIANTS)
VARIANT_META = dict(ob.VARIANT_META)

MANAGEMENT_PROFILES = {
    "canonical_ob_mit_static": {
        "atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
    },
    "live_ob_mit_overlay": {
        "atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
        "trailing_atr": 2.5, "trailing_activate_atr": 0.5,
    },
    "old_inherited_order_block_control": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
    },
    "balanced_static": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
    },
    "tight_static": {
        "atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 30,
    },
    "breakeven_1r": {
        "atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
        "breakeven_r": 1.0,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile, **costs)


def _select(rows):
    return common._select(rows, min_trades=MIN_TRAIN_TRADES)


def _validation_failures(metrics):
    failures = []
    if metrics["trades"] < MIN_VALIDATION_TRADES:
        failures.append("insufficient_validation_sample")
    if (metrics["profit_factor"] or 0.0) < 1.0:
        failures.append("validation_profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("validation_expectancy")
    return failures


def _test_failures(test, stress):
    failures = []
    if test["trades"] < MIN_TEST_TRADES:
        failures.append("insufficient_test_sample")
    failures.extend(common._test_failures(test, stress))
    return failures


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    baseline = MANAGEMENT_PROFILES["canonical_ob_mit_static"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)
    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_ob_mit,
        atr_sl=1.5, atr_tp=4.0, max_hold=40)

    windows = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        windows[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_mode_audited": "BASE_PATH_INP_NXR_ENABLE_FALSE",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "windows": windows,
        },
        "contract_status": (
            "BASE_PATH_FIXED_AND_REPRODUCIBLE_NXR_ON_PATH_UNVALIDATED"),
        "contract_corrections": [
            "compile-time NXR hook now falls back to the base wrapper when NXR is disabled",
            "selector 20 calls an ungated core instead of being rejected by nested selector 15",
            "disabled ORDER_BLOCK no longer consumes the one-shot zone before enabled OB_MIT",
            "OB_MIT assigns its name before NXS_DefaultSLTP so SL1.5/TP4 is no longer dead config",
            "Pine base path uses prior closed rejection and the OB_MIT management profile",
        ],
        "nxr_on_path": {
            "contract": (
                "M15/H1 context zones, M15 closed-bar reaction quality and structural SL/TP"),
            "status": "NOT_OPENED",
            "blocker": (
                "no long M15 dataset aligned with H1 context; frozen H1 covers only a recent fragment"),
            "warning": (
                "the prior documentation and Python alias did not represent this compile-time path"),
        },
        "web_research_scope": (
            "same frozen OB family rules; sources define candidates only and "
            "do not prove XAUUSD performance"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "timing_sensitivity_train_base": {
            "next_open": common._metrics(_run(
                bt.sig_ob_mit, baseline, RANGES["train"])),
            "same_close_legacy": common._metrics(_run(
                bt.sig_ob_mit, baseline, RANGES["train"], entry_mode="same_close")),
        },
        "base_filter_funnel_full_dataset": ob._filter_funnel(candles, ind),
        "execution_audit": _execution_summary(execution),
        "limitations": [
            "base D1 mode is not evidence for the distinct NXR-enabled M15/H1 mode",
            "daily OHLC proxies live-BID touches and cannot reproduce intrabar sequence",
            "fixed-H1 structure and global reaction state remain unavailable over 10 years",
            "spot snapshot omits broker volume, swap and dynamic execution costs",
        ],
    }
    if selected_signal is None:
        positives = [row["name"] for row in signal_rows
                     if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                     and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positives
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positives else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = [{
        "name": name, "params": profile,
        "metrics": common._metrics(_run(
            signal_fn, profile, RANGES["train"])),
    } for name, profile in MANAGEMENT_PROFILES.items()]
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(signal_fn, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = common._metrics(_run(signal_fn, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(
        _run(signal_fn, profile, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = "PROVISIONAL_BASE_EDGE_PASS_NXR_AND_BROKER_GATES_REQUIRED"
    return artifact


def main():
    artifact = run_audit()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
