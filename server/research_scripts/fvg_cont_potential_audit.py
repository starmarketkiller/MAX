#!/usr/bin/env python3
"""Audit staged H4 di FVG_CONT con contratti cross-timeframe espliciti."""
from bisect import bisect_right
from collections import Counter
from datetime import datetime
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/fvg_cont_potential_audit_v1.json"
STRATEGY = "FVG_CONT"
TIMEFRAME = "4h"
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
    "nexus_reaction_contract": "MQL5/Include/NEXUS_v1/NXS_Reaction.mqh",
    "open_source_atr_gap_filter": (
        "https://www.tradingview.com/script/ZeBEYqrH-Fair-Value-Gap-Marker/"),
    "open_source_displacement_context": (
        "https://www.tradingview.com/script/9XR0LViS-CT-Displacement-FVG-Toolkit/"),
    "open_source_volatility_filter": (
        "https://www.tradingview.com/script/UVYMaH7Y-Fair-Value-Gaps-FVG-UAlgo/"),
    "open_source_mtf_displacement": (
        "https://www.tradingview.com/script/E9scvKeU-"
        "Fair-Value-Gap-Zones-MTF-Wait-Close/"),
}

# Congelate prima del TRAIN: nessuna soglia viene riaperta dopo aver visto i
# risultati. Il fixed D1 e' il vero challenger HTF per un ingresso H4; il
# fixed H1 production e' invece un contesto lower-TF e dispone solo di uno
# snapshot recente, quindi viene misurato separatamente senza fare selezione.
SIGNAL_VARIANT_NAMES = (
    "reproducible_core_reaction",
    "legacy_ema50_reaction",
    "same_h4_structure_reaction",
    "fixed_d1_structure_reaction",
    "min_gap_0_10atr_reaction",
    "middle_displacement_0_50atr_reaction",
)

VARIANT_META = {
    "reproducible_core_reaction": (
        "3-candle FVG plus the reproducible directional-reaction half of "
        "NXS_SMCReactionOK; fixed H1/global contradiction omitted explicitly"),
    "legacy_ema50_reaction": (
        "pre-16/07 local EMA50 continuation context, now with production reaction"),
    "same_h4_structure_reaction": (
        "confirmed H4 HH+HL/LH+LL structure, causal and same-timeframe"),
    "fixed_d1_structure_reaction": (
        "confirmed D1 HH+HL/LH+LL structure; actual higher-timeframe challenger"),
    "min_gap_0_10atr_reaction": SOURCES["open_source_atr_gap_filter"],
    "middle_displacement_0_50atr_reaction": SOURCES[
        "open_source_displacement_context"],
}

MANAGEMENT_PROFILES = {
    "canonical_profile_static": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "naked_static_control": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
    },
    "corrected_live_overlay": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
    },
    "balanced_static": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "nearer_target_static": {
        "atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "breakeven_1r": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.0,
    },
}


def _dt(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _last_closed_context_index(context_times, event_time):
    """Indice della barra context chiusa, mai della barra in formazione.

    I timestamp OHLC sono orari di apertura. Una barra context k diventa
    conoscibile solo quando esiste/apre k+1. Vale anche se event_time cade tra
    le due aperture (caso tipico H4 dentro una D1).
    """
    return bisect_right(context_times, event_time) - 2


def _raw_gap(candles, i):
    if i < 2:
        return 0
    if candles[i]["low"] > candles[i - 2]["high"]:
        return 1
    if candles[i]["high"] < candles[i - 2]["low"]:
        return -1
    return 0


def _reaction_gap(candles, i):
    direction = _raw_gap(candles, i)
    if direction and bt._fvg_directional_reaction(candles[i], direction):
        return direction
    return 0


def _legacy_ema50_reaction(candles, ind, i):
    direction = _reaction_gap(candles, i)
    ema50 = ind["ema50"][i]
    if not direction or ema50 is None:
        return 0
    if direction == 1 and candles[i]["close"] > ema50:
        return 1
    if direction == -1 and candles[i]["close"] < ema50:
        return -1
    return 0


def _same_h4_structure_reaction(candles, ind, i):
    direction = _reaction_gap(candles, i)
    return direction if direction == ind["choch_int"][0][i] else 0


def _min_gap_reaction(candles, ind, i, minimum_atr=0.10):
    direction = _reaction_gap(candles, i)
    atr = ind["atr"][i]
    if not direction or not atr:
        return 0
    gap = (candles[i]["low"] - candles[i - 2]["high"] if direction == 1
           else candles[i - 2]["low"] - candles[i]["high"])
    return direction if gap >= minimum_atr * atr else 0


def _displacement_reaction(candles, ind, i, minimum_atr=0.50):
    direction = _reaction_gap(candles, i)
    if not direction or i < 2:
        return 0
    atr = ind["atr"][i - 1]
    middle_body = abs(candles[i - 1]["close"] - candles[i - 1]["open"])
    return direction if atr and middle_body >= minimum_atr * atr else 0


def _fixed_context_signal(context_candles):
    """Allinea un trend strutturale esterno all'istante di decisione H4.

    Il segnale della barra H4 i diventa conoscibile all'apertura di i+1. Si
    usa quindi l'ultima barra context la cui barra successiva e' gia' aperta a
    quell'istante: niente barra esterna incompleta e niente look-ahead.
    """
    context_times = [_dt(bar["time"]) for bar in context_candles]
    context_trend = bt._fractal_choch_series(context_candles, wing=3)[0]
    cache = {"candles": None, "values": None, "available": None}

    def build(candles):
        values = [0] * len(candles)
        available = [False] * len(candles)
        for i in range(2, len(candles) - 1):
            event_time = _dt(candles[i + 1]["time"])
            j = _last_closed_context_index(context_times, event_time)
            if j < 0:
                continue
            available[i] = True
            direction = _reaction_gap(candles, i)
            if direction and context_trend[j] == direction:
                values[i] = direction
        return values, available

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["values"], cache["available"] = build(candles)
        return cache["values"][i]

    signal.availability = lambda candles: build(candles)[1]
    return signal


def _signal_variants(d1_candles):
    variants = {
        "reproducible_core_reaction": bt.sig_fvg_cont_core,
        "legacy_ema50_reaction": _legacy_ema50_reaction,
        "same_h4_structure_reaction": _same_h4_structure_reaction,
        "fixed_d1_structure_reaction": _fixed_context_signal(d1_candles),
        "min_gap_0_10atr_reaction": _min_gap_reaction,
        "middle_displacement_0_50atr_reaction": _displacement_reaction,
    }
    assert tuple(variants) == SIGNAL_VARIANT_NAMES
    return variants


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


def _count(signal_fn, candles, ind):
    values = [signal_fn(candles, ind, i) for i in range(len(candles))]
    return {
        "total": sum(v != 0 for v in values),
        "buy": sum(v == 1 for v in values),
        "sell": sum(v == -1 for v in values),
    }


def _filter_funnel(candles, ind, d1_signal, h1_signal=None):
    counts = Counter()
    for i in range(len(candles)):
        direction = _raw_gap(candles, i)
        if not direction:
            continue
        counts["RAW_GAP"] += 1
        if bt._fvg_directional_reaction(candles[i], direction):
            counts["DIRECTIONAL_REACTION_PASS"] += 1
        else:
            counts["DIRECTIONAL_REACTION_BLOCK"] += 1
        if bt.sig_fvg_cont_ext(candles, ind, i) == direction:
            counts["LEGACY_SYNTHETIC_X4_PASS"] += 1
        else:
            counts["LEGACY_SYNTHETIC_X4_BLOCK"] += 1
        ema200 = ind["ema200"][i]
        blocked = ema200 is not None and (
            (direction == 1 and candles[i]["close"] < ema200)
            or (direction == -1 and candles[i]["close"] > ema200))
        counts["PROFILE_EMA200_BLOCK" if blocked else "PROFILE_EMA200_PASS"] += 1
        if d1_signal(candles, ind, i) == direction:
            counts["FIXED_D1_STRUCTURE_REACTION_PASS"] += 1
    if h1_signal is not None:
        counts["FIXED_H1_STRUCTURE_REACTION_PASS"] = _count(
            h1_signal, candles, ind)["total"]
    return {
        "counts": dict(counts),
        "warning": (
            "legacy synthetic x4 is H4 aggregated by four (~H16), not fixed H1"),
        "unavailable_production_veto": (
            "g_reaction opposite-direction veto depends on shared live BID and "
            "global swing/OB/FVG lifecycle; not reproduced"),
    }


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def _windows(candles):
    result = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        result[name] = {
            "bars": i1 - i0,
            "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }
    return result


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    d1_candles, d1_source = bt._fetch_real("XAUUSD", "1d", require_real=True)
    try:
        h1_candles, h1_source = bt._fetch_real(
            "XAUUSD", "1h", require_real=True)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        h1_candles, h1_source = [], f"UNAVAILABLE:{exc}"

    ind = bt._prep(candles)
    variants = _signal_variants(d1_candles)
    d1_signal = variants["fixed_d1_structure_reaction"]
    h1_signal = _fixed_context_signal(h1_candles) if h1_candles else None
    baseline = MANAGEMENT_PROFILES["canonical_profile_static"]
    signal_rows = [{
        "name": name,
        "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in variants.items()]
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_fvg_cont_core,
        atr_sl=1.0, atr_tp=4.5, max_hold=40)

    h1_recent = {
        "status": "NOT_AVAILABLE", "source": h1_source,
        "selection_use": "FORBIDDEN",
    }
    if h1_signal is not None:
        first_h1 = _dt(h1_candles[0]["time"])
        start_idx = next((i for i in range(len(candles) - 1)
                          if _dt(candles[i + 1]["time"]) > first_h1), None)
        if start_idx is not None and start_idx < len(candles) - 30:
            recent_range = (start_idx / len(candles), 1.0)
            h1_recent = {
                "status": "RECENT_FRAGMENT_ONLY",
                "source": h1_source,
                "context_bars": len(h1_candles),
                "context_first_bar": h1_candles[0]["time"],
                "context_last_bar": h1_candles[-1]["time"],
                "h4_bar_range": recent_range,
                "metrics_with_profile_ema200": common._metrics(
                    _run(h1_signal, baseline, recent_range)),
                "selection_use": "FORBIDDEN_POST_TRAIN_DIAGNOSTIC_ONLY",
            }

    artifact = {
        "schema_version": 1,
        "strategy": STRATEGY,
        "symbol": "XAUUSD",
        "timeframe": TIMEFRAME,
        "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_status_before_audit": "ENABLED_WITH_UNVERIFIED_LEGACY_CLAIMS",
        "dataset": {
            "source": source,
            "bars": len(candles),
            "first_bar": candles[0]["time"],
            "last_bar": candles[-1]["time"],
            "windows": _windows(candles),
            "fixed_d1_source": d1_source,
            "fixed_d1_bars": len(d1_candles),
            "fixed_d1_first_bar": d1_candles[0]["time"],
            "fixed_d1_last_bar": d1_candles[-1]["time"],
        },
        "contract_status": "LEGACY_RESEARCH_PARITY_FALSE_PARTIAL_CORE_FIXED",
        "contract_corrections": [
            "registry no longer maps FVG_CONT to synthetic x4 (~H16) structure mislabeled as fixed H1",
            "reproducible core now includes the mandatory directional OHLC reaction gate",
            "Pine timing corrected from [1]/[3] to current/[2] for closed-bar parity and next-open execution",
            "Pine now includes the directional-reaction half of NXS_SMCReactionOK",
            "H1 documented as fixed lower-timeframe context for an H4 strategy, not HTF/external trend",
            "live ATR trailing now reads ATR from each strategy profile timeframe instead of global M15",
        ],
        "production_contract": {
            "gap": "H4 shift1 low>shift3 high (bull), or shift1 high<shift3 low (bear)",
            "context": "fixed H1 structure trend; lower timeframe relative to H4",
            "reaction": "directional closed H4 candle/pin plus no opposite global g_reaction",
            "profile_gate": "EMA200 on H4",
            "management": "SL1.0 ATR / TP4.5 ATR / max40 H4 bars / trail2.5 after +1.0 H4 ATR",
        },
        "web_research_scope": (
            "rule discovery only; public/open-source indicators do not supply "
            "transferable profitability evidence for XAUUSD"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "timing_sensitivity_train_core": {
            "next_open": common._metrics(_run(
                bt.sig_fvg_cont_core, baseline, RANGES["train"])),
            "same_close_legacy": common._metrics(_run(
                bt.sig_fvg_cont_core, baseline, RANGES["train"],
                entry_mode="same_close")),
        },
        "filter_funnel_full_dataset": _filter_funnel(
            candles, ind, d1_signal, h1_signal),
        "fixed_h1_production_fragment": h1_recent,
        "execution_audit_partial_core": _execution_summary(execution),
        "limitations": [
            "frozen H4 history covers only 2500 bars (about 21 months), not a long market cycle",
            "fixed H1 snapshot starts in March 2026 and cannot participate in TRAIN selection",
            "global reaction contradiction uses live BID and shared zone state not reproduced here",
            "Yahoo spot OHLC omits broker ticks, spread dynamics, swap and volume quality",
            "router, correlation and portfolio gates are outside naked-edge selection",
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

    signal_fn = variants[selected_signal]
    management_rows = [{
        "name": name,
        "params": profile,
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
            "PROVISIONAL_CORE_EDGE_PASS_FULL_H1_GLOBAL_REACTION_AND_BROKER_REQUIRED")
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
