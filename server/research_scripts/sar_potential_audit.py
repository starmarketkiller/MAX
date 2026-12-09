#!/usr/bin/env python3
"""Audit staged H4 del Parabolic SAR e dei suoi blocchi di esecuzione."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/sar_potential_audit_v1.json"
STRATEGY = "SAR"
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
    "mql5_isar": "https://www.mql5.com/en/docs/indicators/isar",
    "tradingview_sar_strategy": (
        "https://www.tradingview.com/support/solutions/43000645065-"
        "parabolic-sar-strategy/"),
    "fidelity_psar": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/PSAR"),
    "fidelity_dmi": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/DMI"),
    "two_centuries_trend_following": "https://arxiv.org/abs/1404.3274",
}


def _sar_signal(*, mode="state", step=0.02, maximum=0.2,
                ema_alignment=True, adx_min=None):
    """Crea una variante congelata senza aggiungerla al registro production.

    ``state`` replica il contratto NEXUS: lato corrente del SAR, eventualmente
    confermato da EMA9/21. ``flip`` emette soltanto quando il SAR cambia lato,
    come la strategia ufficiale TradingView e la definizione stop-and-reverse.
    """
    if mode not in ("state", "flip"):
        raise ValueError("modalita SAR non supportata")
    cache_key = f"_sar_{step:g}_{maximum:g}"

    def signal(candles, ind, i):
        if i < 21:
            return 0
        if cache_key not in ind:
            ind[cache_key] = bt.psar_series(
                candles, af_step=step, af_max=maximum)[0]
        values = ind[cache_key]
        sar = values[i]
        prev_sar = values[i - 1]
        if sar is None or prev_sar is None:
            return 0
        close = candles[i]["close"]
        prev_close = candles[i - 1]["close"]
        below, above = sar < close, sar > close
        if mode == "state":
            buy, sell = below, above
        else:
            buy = prev_sar >= prev_close and below
            sell = prev_sar <= prev_close and above
        if ema_alignment:
            e9, e21 = ind["ema9"][i], ind["ema21"][i]
            if e9 is None or e21 is None:
                return 0
            buy = buy and e9 > e21
            sell = sell and e9 < e21
        if adx_min is not None:
            adx = ind["adx"][i]
            if adx is None or adx < adx_min:
                return 0
        if buy:
            return 1
        if sell:
            return -1
        return 0
    return signal


# Congelati prima di aprire il TRAIN. Le sensibilita' 0.01/0.10 e 0.04/0.40
# circondano i default Wilder/MetaQuotes 0.02/0.20 senza sweep fine dei parametri.
SIGNAL_VARIANTS = {
    "live_state_ema_002_020": bt.sig_sar,
    "official_flip_002_020": _sar_signal(mode="flip", ema_alignment=False),
    "flip_with_live_ema": _sar_signal(mode="flip", ema_alignment=True),
    "state_ema_adx25": _sar_signal(
        mode="state", ema_alignment=True, adx_min=25.0),
    "slow_state_ema_001_010": _sar_signal(
        mode="state", step=0.01, maximum=0.10, ema_alignment=True),
    "fast_state_ema_004_040": _sar_signal(
        mode="state", step=0.04, maximum=0.40, ema_alignment=True),
}

VARIANT_META = {
    "live_state_ema_002_020": "exact current MQL signal semantics",
    "official_flip_002_020": SOURCES["tradingview_sar_strategy"],
    "flip_with_live_ema": (
        "official stop-and-reverse event plus current NEXUS EMA9/21 gate"),
    "state_ema_adx25": (
        "predeclared trend-strength gate against PSAR sideways whipsaw; "
        + SOURCES["fidelity_dmi"]),
    "slow_state_ema_001_010": (
        "predeclared slower sensitivity around the documented 0.02/0.20 default"),
    "fast_state_ema_004_040": (
        "predeclared faster sensitivity around the documented 0.02/0.20 default"),
}


def _psar_close_exit(candles, ind, i, pos):
    sar = ind["psar"][i]
    if sar is None:
        return None
    close = candles[i]["close"]
    if pos["dir"] == 1 and close < sar:
        return "PSAR_CLOSE_EXIT", close
    if pos["dir"] == -1 and close > sar:
        return "PSAR_CLOSE_EXIT", close
    return None


MANAGEMENT_PROFILES = {
    "canonical_raw": {
        "management": {"atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40},
        "exit_override": None,
    },
    "profile_ema200": {
        "management": {
            "atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        },
        "exit_override": None,
    },
    "live_full_overlay": {
        "management": {
            "atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
            "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
        },
        "exit_override": None,
    },
    "stop_and_reverse": {
        "management": {
            "atr_sl": 1.5, "atr_tp": 10.0, "max_hold": 80,
            "allow_flip": True,
        },
        "exit_override": None,
    },
    "psar_close_exit": {
        "management": {"atr_sl": 1.5, "atr_tp": 10.0, "max_hold": 80},
        "exit_override": _psar_close_exit,
    },
    "balanced_static": {
        "management": {"atr_sl": 2.0, "atr_tp": 3.0, "max_hold": 40},
        "exit_override": None,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile["management"], **costs)
    if profile["exit_override"] is not None:
        kwargs["position_exit_overrides"] = {STRATEGY: profile["exit_override"]}
    return bt.run_backtest(**kwargs)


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


def _filter_funnel(candles, ind):
    counts = Counter()
    for i in range(1, len(candles)):
        sar = ind["psar"][i]
        prev_sar = ind["psar"][i - 1]
        e9, e21 = ind["ema9"][i], ind["ema21"][i]
        if sar is None or prev_sar is None or e9 is None or e21 is None:
            counts["WARMUP"] += 1
            continue
        close, prev_close = candles[i]["close"], candles[i - 1]["close"]
        if prev_sar >= prev_close and sar < close:
            counts["PSAR_FLIP_BUY"] += 1
        elif prev_sar <= prev_close and sar > close:
            counts["PSAR_FLIP_SELL"] += 1
        if sar < close:
            counts["RAW_STATE_BUY"] += 1
            counts["LIVE_BUY" if e9 > e21 else "EMA_REJECT_BUY"] += 1
        elif sar > close:
            counts["RAW_STATE_SELL"] += 1
            counts["LIVE_SELL" if e9 < e21 else "EMA_REJECT_SELL"] += 1
        else:
            counts["SAR_EQUALS_CLOSE"] += 1
    return {"classified_bars": len(candles) - 1, "counts": dict(counts)}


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
    baseline = MANAGEMENT_PROFILES["canonical_raw"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)

    raw_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_sar,
        atr_sl=1.5, atr_tp=4.0, max_hold=40)
    profile_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_sar,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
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
        "production_status": "ENABLED_BEFORE_THIS_AUDIT",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": (
            "SIGNAL_SEMANTICS_PARITY_VERIFIED_INDICATOR_BUFFER_NOT_MT5_COMPARED"),
        "parity_contract": {
            "mql_signal": "closed-bar SAR side plus EMA9/EMA21 state",
            "python_signal": "same persistent state, not a one-bar flip",
            "psar_parameters": "step 0.02, maximum 0.20",
            "remaining_gap": (
                "Python uses the standard AF/EP formula, but no exported MT5 "
                "iSAR buffer was available for numeric bar-by-bar comparison"),
            "entry": "next bar open proxy",
        },
        "web_research_scope": (
            "rule discovery only; source performance is not transferred"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "timing_sensitivity_train_live": {
            "next_open": common._metrics(_run(
                bt.sig_sar, baseline, RANGES["train"])),
            "same_close_legacy": common._metrics(_run(
                bt.sig_sar, baseline, RANGES["train"], entry_mode="same_close")),
        },
        "live_filter_funnel_full_dataset": _filter_funnel(candles, ind),
        "execution_audit": {
            "raw_no_ema200": _execution_summary(raw_execution),
            "profile_ema200": _execution_summary(profile_execution),
            "note": "same-close/no-trailing diagnostic; performance uses next-open",
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "H4 OHLC cannot reproduce intrabar SAR stop fills or tick trailing exactly",
            "same-timeframe EMA200 is a profile proxy, not a higher-timeframe feed",
            "numeric parity against the MetaTrader iSAR buffer remains unverified",
            "router MTF/velocity/reaction scoring is outside the naked-edge simulator",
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
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name,
            "params": {**profile["management"],
                       "psar_close_exit": profile["exit_override"] is not None},
            "metrics": common._metrics(
                _run(signal_fn, profile, RANGES["train"])),
        })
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
        artifact["verdict"] = "PROVISIONAL_EDGE_PASS_RISK_AND_BROKER_GATES_REQUIRED"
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
