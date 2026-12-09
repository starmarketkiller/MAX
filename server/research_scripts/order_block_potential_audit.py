#!/usr/bin/env python3
"""Audit staged D1 del core ORDER_BLOCK, con gate production separati."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/order_block_potential_audit_v1.json"
STRATEGY = "ORDER_BLOCK"
TIMEFRAME = "1d"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = {
    "nexus_mql_contract": "MQL5/Include/NEXUS_v1/NXS_Strategies.mqh",
    "open_source_bos_retest": (
        "https://www.tradingview.com/script/GecN34Qq-Order-Blocks/"),
    "open_source_fvg_filter": (
        "https://www.tradingview.com/script/6olBWOE2-TehThomas-Order-Blocks/"),
    "body_full_range_and_fvg_confluence": (
        "https://www.tradingview.com/script/tArXwIQK-"
        "OB-FVG-Volume-Profile-Confluence/"),
    "volume_profile_reference": (
        "https://www.tradingview.com/support/solutions/43000502040-"
        "volume-profile-indicators-basic-concepts/"),
    "support_resistance_evidence": "https://arxiv.org/abs/2101.07410",
}


def _cached_ob_signal(cache_key, **series_kwargs):
    def signal(candles, ind, i):
        if cache_key not in ind:
            ind[cache_key] = bt._ob_series(
                candles, ind["atr"], **series_kwargs)
        return ind[cache_key][i]
    signal._ob_series_kwargs = dict(series_kwargs)
    return signal


# Congelate prima di aprire il TRAIN. Sono regole discrete, non uno sweep fine
# di parametri. Il core NEXUS resta il controllo; le altre forme verificano le
# scelte pubbliche piu' ricorrenti: forza displacement, ampiezza zona, midpoint,
# rejection piu' selettiva e FVG di convalida.
SIGNAL_VARIANTS = {
    "core_body_zone_color": bt.sig_order_block,
    "strict_displacement_1_5atr": _cached_ob_signal(
        "_ob_strict_displacement", displacement_atr=1.5),
    "full_range_zone": _cached_ob_signal(
        "_ob_full_range", zone_mode="full_range"),
    "midpoint_retest": _cached_ob_signal(
        "_ob_midpoint", retest_mode="midpoint"),
    "pin_clv_rejection": _cached_ob_signal(
        "_ob_pin_clv", retest_mode="pin_clv"),
    "fvg_confluence": _cached_ob_signal(
        "_ob_fvg", require_fvg=True),
}

VARIANT_META = {
    "core_body_zone_color": (
        "NEXUS MQL core: BOS + last opposite body zone + fresh retest"),
    "strict_displacement_1_5atr": (
        "predeclared stricter sensitivity around the NEXUS 1.2 ATR threshold"),
    "full_range_zone": SOURCES["body_full_range_and_fvg_confluence"],
    "midpoint_retest": (
        "predeclared 50% mitigation threshold from public OB lifecycle variants"),
    "pin_clv_rejection": (
        "predeclared stricter causal rejection: prior candle wick plus CLV"),
    "fvg_confluence": SOURCES["open_source_fvg_filter"],
}


MANAGEMENT_PROFILES = {
    "canonical_core_static": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
    },
    "profile_local_ema200": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "live_overlay_proxy": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "trailing_atr": 2.5, "trailing_activate_atr": 0.5,
    },
    "balanced_static": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
    },
    "tight_static": {
        "atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 30,
    },
    "breakeven_1r": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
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


def _signal_count(signal_fn, candles, ind):
    values = [signal_fn(candles, ind, i) for i in range(len(candles))]
    return {
        "total": sum(value != 0 for value in values),
        "buy": sum(value == 1 for value in values),
        "sell": sum(value == -1 for value in values),
        "values": values,
    }


def _filter_funnel(candles, ind):
    core_values, state_machine = bt._ob_series(
        candles, ind["atr"], return_diagnostics=True)
    proxy_values = [bt.sig_order_block_ext(candles, ind, i)
                    for i in range(len(candles))]
    ema200 = ind["ema200"]
    counts = Counter()
    for i, signal in enumerate(core_values):
        if signal == 0:
            continue
        counts["CORE_SIGNAL"] += 1
        counts["CORE_BUY" if signal == 1 else "CORE_SELL"] += 1
        if proxy_values[i] == signal:
            counts["SYNTHETIC_X4_STRUCTURE_PASS"] += 1
        else:
            counts["SYNTHETIC_X4_STRUCTURE_BLOCK"] += 1
        trend = ema200[i]
        blocked = trend is not None and (
            (signal == 1 and candles[i]["close"] < trend)
            or (signal == -1 and candles[i]["close"] > trend))
        counts["LOCAL_EMA200_BLOCK" if blocked else "LOCAL_EMA200_PASS"] += 1
    variant_events = {
        name: _signal_count(fn, candles, ind)["total"]
        for name, fn in SIGNAL_VARIANTS.items()
    }
    return {
        "state_machine": state_machine,
        "post_signal_gates": dict(counts),
        "variant_signal_events": variant_events,
        "production_gate_availability": {
            "fixed_h1_structure": (
                "NOT_MEASURABLE_OVER_10Y: frozen H1 snapshot covers only a "
                "recent fragment, not the full D1 history"),
            "global_smc_reaction": (
                "NOT_REPRODUCED: shared multi-zone g_reaction state is absent "
                "from the single-strategy OHLC simulator"),
            "important_lifecycle_effect": (
                "the MQL consumes a one-shot OB signal before wrapper H1/SMC "
                "gates; a blocked signal does not preserve the zone"),
        },
    }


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
    baseline = MANAGEMENT_PROFILES["canonical_core_static"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_order_block,
        atr_sl=1.0, atr_tp=3.0, max_hold=40)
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
        "production_status": "LEGACY_PROFILE_UNVERIFIED_BEFORE_THIS_AUDIT",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": (
            "CORE_STATE_MACHINE_PARITY_FIXED_PRODUCTION_GATES_UNAVAILABLE"),
        "parity_contract": {
            "formation": (
                "MQL shifts 3..10 = Python i-3..i-10; BOS over 15 older bars"),
            "origin": (
                "last opposite candle in six older bars; missing origin means no zone"),
            "zone": "origin candle body, persistent for at most 20 new bars",
            "retest": (
                "previous closed candle supplies invalidation/rejection; current "
                "bar range proxies live BID touch"),
            "entry": "next bar open; conservative relative to live intrabar fill",
        },
        "contract_corrections": [
            "displacement index corrected from i-(shift-1) to i-shift",
            "removed false fallback from missing opposite origin to impulse candle",
            "invalidation/rejection moved from touch candle to previous closed candle",
            "ORDER_BLOCK and OB_MIT registry no longer label synthetic x4 CHOCH as fixed H1",
            "Pine invalidation/rejection moved to close[1]/open[1]",
        ],
        "web_research_scope": (
            "rule discovery only; source popularity and performance are not "
            "evidence of profitability on XAUUSD"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "timing_sensitivity_train_core": {
            "next_open": common._metrics(_run(
                bt.sig_order_block, baseline, RANGES["train"])),
            "same_close_legacy": common._metrics(_run(
                bt.sig_order_block, baseline, RANGES["train"],
                entry_mode="same_close")),
        },
        "filter_funnel_full_dataset": _filter_funnel(candles, ind),
        "execution_audit": _execution_summary(execution),
        "limitations": [
            "XAUUSD spot daily snapshot is not broker tick data and omits swap/rollover",
            "daily OHLC cannot reproduce the EA live-BID touch price or intrabar path",
            "the exact fixed-H1 structure gate is unavailable over the 10-year D1 sample",
            "NXS_SMCReactionOK depends on global multi-zone EA state not reproduced here",
            "the volume-based web variant was not admitted because this OHLC snapshot has no trustworthy broker volume",
            "router scoring, correlation vetoes and portfolio interactions are outside naked-edge selection",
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
    artifact["test_failures"] = _test_failures(
        artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = (
            "PROVISIONAL_CORE_EDGE_PASS_PRODUCTION_GATES_AND_BROKER_REQUIRED")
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
