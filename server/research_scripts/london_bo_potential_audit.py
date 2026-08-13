#!/usr/bin/env python3
"""Audit staged H1 di LONDON_BO dopo la correzione del contratto temporale."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/london_bo_potential_audit_v1.json"
STRATEGY = "LONDON_BO"
TIMEFRAME = "1h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = {
    "ig_london_session": (
        "https://www.ig.com/en-ch/learn-to-trade/ig-academy/"
        "a-look-at-forex-trading-strategies/trading-the-london-session"),
    "oanda_breakout_guide": (
        "https://www.oanda.com/eu-cz/blog/breakout-trading-strategy"),
    "lse_range_breaks": "https://researchonline.lse.ac.uk/119184/",
    "umea_orb": "https://swopec.hhs.se/umnees/abs/umnees0845.htm",
    "ieee_torb": "https://doi.org/10.1109/ACCESS.2019.2899177",
}


def _ctx(candles, ind, i):
    sess = ind["sess"]
    if i < 1 or sess["session"][i] != "LONDON":
        return None
    ah, al, atr = sess["asian_hi"][i], sess["asian_lo"][i], ind["atr"][i]
    if ah is None or al is None or not atr or atr <= 0:
        return None
    cur = candles[i]
    width = cur["high"] - cur["low"]
    if width <= 0:
        return None
    return sess, ah, al, atr, cur, width


def _breakout_signal(*, body_atr=0.5, buffer_atr=0.15, min_clv=0.6,
                     require_first_cross=False, london_end_hour=None,
                     max_asian_range_atr=None):
    """Costruisce challenger congelati senza leggere alcun risultato."""
    def signal(candles, ind, i):
        ctx = _ctx(candles, ind, i)
        if ctx is None:
            return 0
        sess, ah, al, atr, cur, width = ctx
        if london_end_hour is not None and sess["hour"][i] >= london_end_hour:
            return 0
        if max_asian_range_atr is not None and (ah - al) > max_asian_range_atr * atr:
            return 0
        body = abs(cur["close"] - cur["open"])
        if body < body_atr * atr:
            return 0
        up_level, down_level = ah + buffer_atr * atr, al - buffer_atr * atr
        buy = cur["close"] > up_level and (cur["close"] - cur["low"]) / width >= min_clv
        sell = cur["close"] < down_level and (cur["high"] - cur["close"]) / width >= min_clv
        if require_first_cross:
            prev = candles[i - 1]
            same_day = sess["date"][i - 1] == sess["date"][i]
            buy = buy and same_day and prev["close"] <= up_level
            sell = sell and same_day and prev["close"] >= down_level
        return 1 if buy else (-1 if sell else 0)
    return signal


def _retest_signal(candles, ind, i):
    """Breakout confermato sulla barra prima, retest e rigetto su quella corrente."""
    ctx = _ctx(candles, ind, i)
    if ctx is None:
        return 0
    sess, ah, al, atr, cur, width = ctx
    if sess["date"][i - 1] != sess["date"][i]:
        return 0
    prev = candles[i - 1]
    up_level, down_level = ah + 0.05 * atr, al - 0.05 * atr
    buy = (prev["close"] > up_level and cur["low"] <= ah + 0.10 * atr
           and cur["close"] > ah and cur["close"] > cur["open"]
           and (cur["close"] - cur["low"]) / width >= 0.6)
    sell = (prev["close"] < down_level and cur["high"] >= al - 0.10 * atr
            and cur["close"] < al and cur["close"] < cur["open"]
            and (cur["high"] - cur["close"]) / width >= 0.6)
    return 1 if buy else (-1 if sell else 0)


def _direction_only(signal_fn, direction):
    def signal(candles, ind, i):
        value = signal_fn(candles, ind, i)
        return value if value == direction else 0
    return signal


SIGNAL_VARIANTS = {
    "corrected_live_h1": bt.sig_london_bo,
    "confirmed_close_first_cross": _breakout_signal(
        body_atr=0.0, buffer_atr=0.0, min_clv=0.5, require_first_cross=True),
    "quality_first_cross": _breakout_signal(require_first_cross=True),
    "early_london_quality_first_cross": _breakout_signal(
        require_first_cross=True, london_end_hour=10),
    "contracted_asia_quality_first_cross": _breakout_signal(
        require_first_cross=True, max_asian_range_atr=4.0),
    "confirmed_breakout_retest_rejection": _retest_signal,
}

VARIANT_META = {
    "corrected_live_h1": "current MQL signal on the corrected session-safe H1 profile",
    "confirmed_close_first_cross": SOURCES["oanda_breakout_guide"],
    "quality_first_cross": "current body/buffer/CLV filters plus one-shot crossing",
    "early_london_quality_first_cross": SOURCES["ig_london_session"],
    "contracted_asia_quality_first_cross": SOURCES["umea_orb"],
    "confirmed_breakout_retest_rejection": SOURCES["oanda_breakout_guide"],
}


def _asian_range_2r(candles, ind, i, direction, entry, atr):
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    if ah is None or al is None:
        return None
    sl = (al - 0.15 * atr) if direction == 1 else (ah + 0.15 * atr)
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    return sl, entry + direction * 2.0 * risk


def _end_of_london_exit(candles, ind, i, pos):
    if ind["sess"]["session"][i] != "LONDON":
        return "SESSION_EXIT", candles[i]["close"]
    return None


MANAGEMENT_PROFILES = {
    "canonical_static": {
        "management": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40},
        "sltp_override": None, "exit_override": None,
    },
    "ema200_static": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        },
        "sltp_override": None, "exit_override": None,
    },
    "corrected_live_full_overlay": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
            "trailing_atr": 2.5, "trailing_activate_atr": 0.5,
        },
        "sltp_override": None, "exit_override": None,
    },
    "balanced_static": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 24},
        "sltp_override": None, "exit_override": None,
    },
    "asian_range_structural_2r": {
        "management": {"atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 24},
        "sltp_override": _asian_range_2r, "exit_override": None,
    },
    "london_session_only": {
        "management": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 12},
        "sltp_override": None, "exit_override": _end_of_london_exit,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile["management"], **costs)
    if profile["sltp_override"] is not None:
        kwargs["sltp_overrides"] = {STRATEGY: profile["sltp_override"]}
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


def _signal_count(candles, signal_fn=bt.sig_london_bo):
    ind = bt._prep(candles)
    return sum(signal_fn(candles, ind, i) != 0 for i in range(1, len(candles)))


def _timeframe_contract_diagnostics():
    rows = {}
    for timeframe in ("1d", "4h", "1h"):
        candles, source = bt._fetch_real("XAUUSD", timeframe, require_real=True)
        rows[timeframe] = {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "canonical_signal_bars": _signal_count(candles),
        }
    rows["interpretation"] = {
        "1d": "invalid: closed daily candle belongs to the previous day while the live gate uses today's London session",
        "4h": "invalid for parity: a candle can straddle the 07:00 Asia/London boundary",
        "1h": "selected before performance: preserves half-open session boundaries",
    }
    return rows


def _filter_funnel(candles):
    ind = bt._prep(candles)
    counts = Counter()
    for i in range(1, len(candles)):
        sess = ind["sess"]
        if sess["session"][i] != "LONDON":
            counts["OUTSIDE_LONDON"] += 1
            continue
        ah, al, atr = sess["asian_hi"][i], sess["asian_lo"][i], ind["atr"][i]
        if ah is None or al is None:
            counts["NO_ASIAN_RANGE"] += 1
            continue
        if not atr or atr <= 0:
            counts["ATR_WARMUP"] += 1
            continue
        cur = candles[i]
        width, body = cur["high"] - cur["low"], abs(cur["close"] - cur["open"])
        if width <= 0:
            counts["ZERO_RANGE"] += 1
        elif body < 0.5 * atr:
            counts["BODY_TOO_SMALL"] += 1
        elif cur["close"] > ah + 0.15 * atr:
            if (cur["close"] - cur["low"]) / width >= 0.6:
                counts["RAW_BUY"] += 1
            else:
                counts["CLV_REJECT_BUY"] += 1
        elif cur["close"] < al - 0.15 * atr:
            if (cur["high"] - cur["close"]) / width >= 0.6:
                counts["RAW_SELL"] += 1
            else:
                counts["CLV_REJECT_SELL"] += 1
        else:
            counts["INSIDE_BUFFER"] += 1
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
    baseline = MANAGEMENT_PROFILES["canonical_static"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)

    raw_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_london_bo,
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    profile_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_london_bo,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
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
        "production_status_before_audit": "ENABLED_WITH_INVALID_D1_PROFILE",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "UTC as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": "LIVE_CONTRACT_CORRECTED_TO_H1",
        "contract_corrections": [
            "profile timeframe D1 -> H1",
            "Asian range end changed from inclusive 07:00 to half-open [00:00,07:00)",
        ],
        "timeframe_contract_diagnostics": _timeframe_contract_diagnostics(),
        "web_research_scope": "rule discovery only; source performance is not transferred to XAUUSD",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "live_filter_funnel_full_dataset": _filter_funnel(candles),
        "execution_audit": {
            "raw_no_ema200": _execution_summary(raw_execution),
            "profile_ema200": _execution_summary(profile_execution),
            "note": "same-close/no-trailing blocker diagnostic; performance uses next-open",
        },
        "limitations": [
            "H1 snapshot covers only about five months and cannot establish long-horizon robustness",
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "fixed GMT session hours do not yet adjust the London window for UK daylight saving time",
            "MQL Asian range is built from M15 while research reconstructs the same aligned range from H1 OHLC",
            "global trailing is approximated from OHLC rather than ticks",
        ],
    }
    if selected_signal is None:
        positives = [row["name"] for row in signal_rows
                     if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                     and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positives
        # La scomposizione per lato sopra ha mostrato il SELL positivo soltanto
        # dopo aver letto il TRAIN. Lo misuriamo per capire se i BUY bloccavano
        # ulteriori SELL, ma non puo' diventare un vincitore selezionabile sullo
        # stesso dataset e non ottiene accesso agli holdout.
        artifact["post_train_direction_diagnostic_not_selectable"] = {
            "origin": "SELL-only discovered from corrected_live_h1 TRAIN side decomposition",
            "metrics": common._metrics(_run(
                _direction_only(bt.sig_london_bo, -1), baseline,
                RANGES["train"])),
            "holdout_policy": "validation and test remain sealed; requires fresh preregistered data",
        }
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positives else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name,
            "params": {
                **profile["management"],
                "asian_range_sltp": profile["sltp_override"] is not None,
                "session_exit": profile["exit_override"] is not None,
            },
            "metrics": common._metrics(_run(signal_fn, profile, RANGES["train"])),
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
