#!/usr/bin/env python3
"""Audit staged H4 di IFVG: contratto base e varianti stateful congelate."""
from collections import Counter
from dataclasses import dataclass
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/ifvg_potential_audit_v1.json"
STRATEGY = "IFVG"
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
    "nexus_base_contract": "MQL5/Include/NEXUS_v1/NXS_Strategies_SMC.mqh",
    "nexus_structure_contract": "MQL5/Include/NEXUS_v1/NXS_Structure.mqh",
    "nexus_nxr_contract": "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh",
    "public_stateful_flip_lifecycle": (
        "https://www.tradingview.com/script/eReDWB2w-"
        "edgeful-iFVG-inverse-fair-value-gaps/"),
    "open_source_untouched_before_flip": (
        "https://www.tradingview.com/script/rnVyPTMO/"),
    "public_close_only_invalidation": (
        "https://www.tradingview.com/script/q3MgTIF7-"
        "FVG-Invalidation-Alerts/"),
    "public_close_or_wick_retest": (
        "https://www.tradingview.com/script/JT17jO6n-"
        "Time-Based-Fair-Value-Gaps-FVG-with-Inversions-iFVG/"),
    "public_immediate_ifvg_after_sequence": (
        "https://www.tradingview.com/script/PYg9cFMp-"
        "Inversion-Fair-Value-Gap-Model-PJ-Trades/"),
}


def _fixed_age_no_choch(candles, ind, i):
    """Ablazione causale: contratto base senza il CHoCH sulla stessa barra."""
    if i < 4:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    h2, l2 = candles[i - 1]["high"], candles[i - 1]["low"]
    h4, l4 = candles[i - 3]["high"], candles[i - 3]["low"]
    close, open_ = candles[i]["close"], candles[i]["open"]
    body = abs(close - open_)
    if (l2 > h4 + 0.2 * atr and close < h4 and close < open_
            and body > 0.3 * atr):
        return -1
    if (h2 < l4 - 0.2 * atr and close > l4 and close > open_
            and body > 0.3 * atr):
        return 1
    return 0


def _fixed_age_close_only(candles, ind, i):
    """Controllo diagnostico: invalidazione completa, senza reazione/CHoCH."""
    if i < 4:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    h2, l2 = candles[i - 1]["high"], candles[i - 1]["low"]
    h4, l4 = candles[i - 3]["high"], candles[i - 3]["low"]
    close = candles[i]["close"]
    if l2 > h4 + 0.2 * atr and close < h4:
        return -1
    if h2 < l4 - 0.2 * atr and close > l4:
        return 1
    return 0


class StatefulIFVG:
    """FVG persistente -> chiusura oltre il bordo -> IFVG immediato/retest.

    Il modello e' intenzionalmente H4 e non pretende di replicare NXR, che
    costruisce il contesto su M15/H1 e attiva il trade con una reazione M5.
    """

    def __init__(self, *, gap_atr=0.2, require_untouched=False,
                 entry="immediate", confirmation="close_reclaim",
                 max_age=80, max_retests=1):
        self.gap_atr = float(gap_atr)
        self.require_untouched = bool(require_untouched)
        self.entry = entry
        self.confirmation = confirmation
        self.max_age = int(max_age)
        self.max_retests = int(max_retests)
        self._candles = None
        self._ind = None
        self._signals = None
        self._levels = None
        self._stats = None

    def _new_gap(self, candles, ind, i):
        if i < 2:
            return None
        atr = ind["atr"][i]
        if not atr:
            return None
        direction = 0
        lower = upper = 0.0
        if candles[i]["low"] > candles[i - 2]["high"]:
            direction = 1
            lower, upper = candles[i - 2]["high"], candles[i]["low"]
        elif candles[i]["high"] < candles[i - 2]["low"]:
            direction = -1
            lower, upper = candles[i]["high"], candles[i - 2]["low"]
        if not direction or upper - lower < self.gap_atr * atr:
            return None
        return {
            "direction": direction, "lower": lower, "upper": upper,
            "formed_i": i, "touches": 0,
        }

    @staticmethod
    def _intersects(bar, zone):
        return bar["high"] >= zone["lower"] and bar["low"] <= zone["upper"]

    def _retest_confirmation(self, bar, atr, zone):
        direction = zone["direction"]
        if self.confirmation == "wick_touch":
            return True
        if self.confirmation == "close_reclaim":
            if direction == 1:
                return bar["close"] > zone["upper"] and bar["close"] > bar["open"]
            return bar["close"] < zone["lower"] and bar["close"] < bar["open"]
        if self.confirmation == "directional_body":
            body = abs(bar["close"] - bar["open"])
            return body > 0.25 * atr and (
                bar["close"] > bar["open"] if direction == 1
                else bar["close"] < bar["open"])
        raise ValueError(f"conferma IFVG sconosciuta: {self.confirmation}")

    def _build(self, candles, ind):
        signals = [0] * len(candles)
        levels = [None] * len(candles)
        fvgs = []
        inverses = []
        stats = Counter()

        for i, bar in enumerate(candles):
            atr = ind["atr"][i]
            signal_candidates = []

            # Un IFVG nasce solo dopo la chiusura invalidante: quella stessa
            # candela non puo' anche fungere da retest.
            inverse_survivors = []
            for zone in inverses:
                if i <= zone["inverted_i"]:
                    inverse_survivors.append(zone)
                    continue
                if i - zone["inverted_i"] > self.max_age:
                    stats["IFVG_AGE_EXPIRED"] += 1
                    continue
                invalid = (
                    bar["close"] < zone["lower"] if zone["direction"] == 1
                    else bar["close"] > zone["upper"])
                if invalid:
                    stats["IFVG_REINVALIDATED"] += 1
                    continue
                if not self._intersects(bar, zone):
                    inverse_survivors.append(zone)
                    continue
                zone["retests"] += 1
                stats["IFVG_RETEST"] += 1
                confirmed = bool(atr) and self._retest_confirmation(bar, atr, zone)
                stats["RETEST_CONFIRM_PASS" if confirmed else "RETEST_CONFIRM_BLOCK"] += 1
                if confirmed:
                    signal_candidates.append(zone)
                    stats["RETEST_SIGNAL_CANDIDATE"] += 1
                    continue
                if zone["retests"] >= self.max_retests:
                    stats["RETEST_BUDGET_EXPIRED"] += 1
                    continue
                inverse_survivors.append(zone)
            inverses = inverse_survivors

            fvg_survivors = []
            for zone in fvgs:
                if i <= zone["formed_i"]:
                    fvg_survivors.append(zone)
                    continue
                if i - zone["formed_i"] > self.max_age:
                    stats["FVG_AGE_EXPIRED"] += 1
                    continue
                invalid = (
                    bar["close"] < zone["lower"] if zone["direction"] == 1
                    else bar["close"] > zone["upper"])
                if invalid:
                    stats["FVG_CLOSE_INVALIDATED"] += 1
                    if self.require_untouched and zone["touches"] > 0:
                        stats["FRESHNESS_BLOCK"] += 1
                        continue
                    inverse = {
                        "direction": -zone["direction"],
                        "lower": zone["lower"], "upper": zone["upper"],
                        "formed_i": zone["formed_i"], "inverted_i": i,
                        "retests": 0,
                    }
                    stats["IFVG_CREATED"] += 1
                    if self.entry == "immediate":
                        signal_candidates.append(inverse)
                        stats["IMMEDIATE_SIGNAL_CANDIDATE"] += 1
                    else:
                        inverses.append(inverse)
                    continue
                if self._intersects(bar, zone):
                    zone["touches"] += 1
                    stats["FVG_PREBREAK_TOUCH"] += 1
                fvg_survivors.append(zone)
            fvgs = fvg_survivors

            if signal_candidates:
                chosen = max(signal_candidates, key=lambda z: (
                    z.get("inverted_i", -1), z["formed_i"]))
                signals[i] = chosen["direction"]
                levels[i] = (chosen["lower"], chosen["upper"])
                stats["SIGNAL_BAR"] += 1

            gap = self._new_gap(candles, ind, i)
            if gap is not None:
                fvgs.append(gap)
                stats["FVG_CREATED"] += 1
                for direction in (1, -1):
                    same = [z for z in fvgs if z["direction"] == direction]
                    if len(same) > 40:
                        oldest = min(same, key=lambda z: z["formed_i"])
                        fvgs.remove(oldest)
                        stats["FVG_CAPACITY_EXPIRED"] += 1

        return signals, levels, dict(stats)

    def _ensure(self, candles, ind):
        if self._candles is not candles or self._ind is not ind:
            self._candles = candles
            self._ind = ind
            self._signals, self._levels, self._stats = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def sltp(self, candles, ind, i, direction, entry, atr):
        self._ensure(candles, ind)
        level = self._levels[i]
        if level is None:
            return None
        lower, upper = level
        if direction == 1:
            return min(lower - 0.5 * atr, entry - 0.05 * atr), entry + 2.4 * atr
        return max(upper + 0.5 * atr, entry + 0.05 * atr), entry - 2.4 * atr

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return dict(self._stats)


@dataclass(frozen=True)
class Candidate:
    name: str
    definition: str
    signal: object
    sltp: object
    stateful: object = None


_PERSISTENT_020 = StatefulIFVG(gap_atr=0.2, entry="immediate")
_PERSISTENT_ALL = StatefulIFVG(gap_atr=0.0, entry="immediate")
_FRESH_ONLY = StatefulIFVG(
    gap_atr=0.2, require_untouched=True, entry="immediate")
_RETEST_CLOSE = StatefulIFVG(
    gap_atr=0.2, entry="retest", confirmation="close_reclaim", max_retests=2)
_RETEST_WICK = StatefulIFVG(
    gap_atr=0.2, entry="retest", confirmation="wick_touch", max_retests=1)

SIGNAL_CANDIDATES = {
    "production_fixed_age_reaction_choch": Candidate(
        "production_fixed_age_reaction_choch",
        "MQL base: shift4/2 gap, shift1 full close invalidation + body0.3ATR + same-bar CHoCH",
        bt.sig_ifvg, bt._ifvg_sl_tp),
    "fixed_age_reaction_no_choch": Candidate(
        "fixed_age_reaction_no_choch",
        "blocker ablation: same fixed-age gap and reaction, without same-bar CHoCH",
        _fixed_age_no_choch, bt._ifvg_sl_tp),
    "fixed_age_close_only": Candidate(
        "fixed_age_close_only",
        "blocker control: fixed-age gap and full close invalidation only",
        _fixed_age_close_only, bt._ifvg_sl_tp),
    "stateful_close_inversion_020": Candidate(
        "stateful_close_inversion_020",
        "persistent FVG >=0.2ATR; immediate entry after a later full close invalidation",
        _PERSISTENT_020.signal, _PERSISTENT_020.sltp, _PERSISTENT_020),
    "stateful_close_inversion_all_gaps": Candidate(
        "stateful_close_inversion_all_gaps",
        "persistent standard FVG without ATR minimum; immediate full-close inversion",
        _PERSISTENT_ALL.signal, _PERSISTENT_ALL.sltp, _PERSISTENT_ALL),
    "stateful_fresh_only_close_inversion": Candidate(
        "stateful_fresh_only_close_inversion",
        "persistent FVG >=0.2ATR; only untouched gaps may invert, immediate entry",
        _FRESH_ONLY.signal, _FRESH_ONLY.sltp, _FRESH_ONLY),
    "stateful_first_retest_close_reclaim": Candidate(
        "stateful_first_retest_close_reclaim",
        "after close inversion, first/two retest must close back beyond the near edge",
        _RETEST_CLOSE.signal, _RETEST_CLOSE.sltp, _RETEST_CLOSE),
    "stateful_first_retest_wick_touch": Candidate(
        "stateful_first_retest_wick_touch",
        "after close inversion, first later wick touch enters at next H4 open",
        _RETEST_WICK.signal, _RETEST_WICK.sltp, _RETEST_WICK),
}

MANAGEMENT_PROFILES = {
    "canonical_static": {
        "target_mode": "atr_2.4", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "corrected_live_overlay": {
        "target_mode": "atr_2.4", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
    },
    "no_ema_static_control": {"target_mode": "atr_2.4", "max_hold": 40},
    "nearer_target_2atr": {
        "target_mode": "atr_2.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "wider_target_3atr": {
        "target_mode": "atr_3.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "structural_2r": {
        "target_mode": "risk_2.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "structural_3r": {
        "target_mode": "risk_3.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "breakeven_1r": {
        "target_mode": "atr_2.4", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.0,
    },
}


def _targeted_sltp(candidate, mode):
    kind, value = mode.split("_", 1)
    multiplier = float(value)

    def sltp(candles, ind, i, direction, entry, atr):
        base = candidate.sltp(candles, ind, i, direction, entry, atr)
        if base is None:
            return None
        sl, _ = base
        if kind == "atr":
            tp = entry + direction * multiplier * atr
        elif kind == "risk":
            tp = entry + direction * multiplier * abs(entry - sl)
        else:
            raise ValueError(f"target mode sconosciuto: {mode}")
        return sl, tp

    return sltp


def _run(candidate, profile, bar_range, costs=COSTS):
    params = dict(profile)
    target_mode = params.pop("target_mode")
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode="next_open",
        signal_overrides={STRATEGY: candidate.signal},
        sltp_overrides={STRATEGY: _targeted_sltp(candidate, target_mode)},
        **params, **costs)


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


def _base_funnel(candles, ind):
    counts = Counter()
    for i in range(4, len(candles) - 1):
        atr = ind["atr"][i]
        if not atr:
            continue
        h2, l2 = candles[i - 1]["high"], candles[i - 1]["low"]
        h4, l4 = candles[i - 3]["high"], candles[i - 3]["low"]
        close, open_ = candles[i]["close"], candles[i]["open"]
        body = abs(close - open_)
        bull_gap = l2 > h4 + 0.2 * atr
        bear_gap = h2 < l4 - 0.2 * atr
        counts["BULL_FIXED_AGE_GAP"] += int(bull_gap)
        counts["BEAR_FIXED_AGE_GAP"] += int(bear_gap)
        inv_down = bull_gap and close < h4
        inv_up = bear_gap and close > l4
        counts["FULL_CLOSE_INVALIDATION_DOWN"] += int(inv_down)
        counts["FULL_CLOSE_INVALIDATION_UP"] += int(inv_up)
        reaction_down = inv_down and close < open_ and body > 0.3 * atr
        reaction_up = inv_up and close > open_ and body > 0.3 * atr
        counts["REACTION_PASS_DOWN"] += int(reaction_down)
        counts["REACTION_PASS_UP"] += int(reaction_up)
        choch_up = ind["choch_int"][1][i]
        choch_down = ind["choch_int"][2][i]
        counts["CHOCH_UP_ALL_BARS"] += int(choch_up)
        counts["CHOCH_DOWN_ALL_BARS"] += int(choch_down)
        raw_buy = reaction_up and choch_up
        raw_sell = reaction_down and choch_down
        counts["SAME_BAR_CHOCH_BLOCK"] += int(
            (reaction_up and not choch_up) or (reaction_down and not choch_down))
        counts["RAW_BUY"] += int(raw_buy)
        counts["RAW_SELL"] += int(raw_sell)
        if raw_buy or raw_sell:
            direction = 1 if raw_buy else -1
            next_open = candles[i + 1]["open"]
            ema = ind["ema200"][i]
            blocked = ema is not None and (
                (direction == 1 and next_open < ema) or
                (direction == -1 and next_open > ema))
            counts["EMA200_BLOCK"] += int(blocked)
            counts["PROFILE_PASS"] += int(not blocked)
    return dict(counts)


def _profile_gate_funnel(candles, ind, candidate):
    """Conta solo segnale e gate EMA; non usa esiti futuri o holdout P/L."""
    counts = Counter()
    for i in range(4, len(candles) - 1):
        direction = candidate.signal(candles, ind, i)
        if direction == 0:
            continue
        side = "BUY" if direction == 1 else "SELL"
        counts["RAW_SIGNAL_BAR"] += 1
        counts[f"RAW_{side}"] += 1
        ema = ind["ema200"][i]
        next_open = candles[i + 1]["open"]
        blocked = ema is not None and (
            (direction == 1 and next_open < ema) or
            (direction == -1 and next_open > ema))
        if blocked:
            counts["EMA200_BLOCK"] += 1
            counts[f"EMA200_BLOCK_{side}"] += 1
        else:
            counts["EMA200_PASS"] += 1
            counts[f"EMA200_PASS_{side}"] += 1
    return dict(counts)


def _windows(candles):
    result = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        result[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }
    return result


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    baseline = MANAGEMENT_PROFILES["canonical_static"]
    signal_rows = [{
        "name": name, "definition": candidate.definition,
        "metrics": common._metrics(_run(candidate, baseline, RANGES["train"])),
    } for name, candidate in SIGNAL_CANDIDATES.items()]
    selected_signal = _select(signal_rows)

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_mode_audited": "BASE_PATH_INP_NXR_ENABLE_FALSE",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "windows": _windows(candles),
        },
        "contract_status": "BASE_PARITY_VERIFIED_PINE_ONE_BAR_DELAY_FIXED",
        "contract_corrections": [
            "Python maps MQL shift1 to the just-closed signal bar and shifts2/4 to i-1/i-3",
            "fractal CHoCH confirms the latest eligible wing-3 pivot at MQL shift4 without look-ahead",
            "Pine no longer evaluates close[1] with gap bars [2]/[4], which was one H4 bar late",
            "all research entries use the next H4 open after the closed-bar signal",
            "NXR ON remains a separate M15/H1 context plus M5 reaction engine",
        ],
        "production_contract": {
            "base_gap": "fixed shifts4/2 with width >0.2 H4 ATR",
            "base_confirmation": "shift1 full close invalidation, directional body >0.3 ATR and same-bar CHoCH",
            "base_management": "gap edge +/-0.5 ATR, TP2.4 ATR and EMA200 profile gate",
            "overlay": "trail2.5 ATR after +1.0 ATR",
        },
        "web_research_scope": (
            "public scripts freeze mechanical challengers only; no public "
            "profit claim is transferred to XAUUSD"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "base_gate_funnel_full_dataset": _base_funnel(candles, ind),
        "profile_gate_funnel_full_dataset": {
            name: _profile_gate_funnel(candles, ind, candidate)
            for name, candidate in SIGNAL_CANDIDATES.items()
        },
        "stateful_census_full_dataset": {
            name: candidate.stateful.census(candles, ind)
            for name, candidate in SIGNAL_CANDIDATES.items()
            if candidate.stateful is not None
        },
        "nxr_on_path": {
            "status": "NOT_OPENED",
            "contract": (
                "persistent M15/H1 FVG zones, close-through inversion, "
                "later M5 zone reaction and structural-liquidity target"),
            "blocker": (
                "no multi-year aligned M15+H1+M5 series; the local M5 tick "
                "snapshot covers one day only"),
            "selection_use": "FORBIDDEN",
        },
        "limitations": [
            "the frozen H4 snapshot has 2500 bars and is much shorter than the desired multi-year intraday test",
            "each split rebuilds indicators and stateful zones inside its own window",
            "H4 OHLC cannot resolve intrabar stop/target ordering; the engine uses adverse-first ordering",
            "Yahoo spot OHLC omits broker ticks, dynamic spread, swap and executable volume",
            "router, portfolio correlation and account gates are outside naked-edge selection",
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

    candidate = SIGNAL_CANDIDATES[selected_signal]
    management_rows = [{
        "name": name, "params": profile,
        "metrics": common._metrics(_run(candidate, profile, RANGES["train"])),
    } for name, profile in MANAGEMENT_PROFILES.items()]
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(candidate, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = common._metrics(_run(
        candidate, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(_run(
        candidate, profile, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(
        artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = "PROVISIONAL_H4_EDGE_PASS_NXR_AND_BROKER_REQUIRED"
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
