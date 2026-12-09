"""Malaysian SNR V2: causal, source-driven signal engine.

The legacy research and live implementations reduce Malaysian SNR to a
same-timeframe close-extreme rejection.  The supplied course drawings instead
describe a lifecycle:

    close/open or momentum origin -> touch/rejection -> optional LTF break
    -> pullback -> entry, with a full-body break creating a flipped SNR.

This module keeps those families and entry modes separate.  It is deliberately
implemented as a research signal override first; live activation remains off
until the contract and out-of-sample tests pass.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Iterable

from research_scripts.malaysian_snr_confluence import (
    TrendlineConfluenceConfig,
    find_trendline_confluence,
)


def _bull(bar):
    return bar["close"] > bar["open"]


def _bear(bar):
    return bar["close"] < bar["open"]


def _body_low(bar):
    return min(bar["open"], bar["close"])


def _body_high(bar):
    return max(bar["open"], bar["close"])


def _parse_time(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class MalaysianSNRV2Config:
    """Frozen mechanical interpretation of one visual setup family."""

    base_minutes: int = 60
    setup_minutes: int = 240
    entry_family: str = "gap"  # classic | gap | flip
    confirmation: str = "direct"  # direct | breakout_pullback
    atr_period: int = 14
    momentum_atr: float = 0.80
    momentum_body_fraction: float = 0.55
    line_buffer_atr: float = 0.015
    minimum_line_buffer: float = 0.0
    wick_fraction: float = 0.18
    structure_lookback: int = 5
    pullback_tolerance_atr: float = 0.08
    max_touches: int = 3
    max_age_setup_bars: int = 120
    confirmation_expiry_bars: int = 20
    stop_buffer_atr: float = 0.10
    confluence_mode: str = "none"  # none | marriage | qmx
    trendline_lookback_bars: int = 96
    trendline_pivot_radius: int = 1
    trendline_min_anchor_gap_bars: int = 3
    trendline_spacing_tolerance: float = 0.75
    trendline_price_tolerance_atr: float = 0.20
    trendline_kind: str = "directional"  # directional | any

    def __post_init__(self):
        if self.entry_family not in ("classic", "gap", "flip"):
            raise ValueError("entry_family must be classic, gap or flip")
        if self.confirmation not in ("direct", "breakout_pullback"):
            raise ValueError("confirmation must be direct or breakout_pullback")
        if self.confluence_mode not in ("none", "marriage", "qmx"):
            raise ValueError("confluence_mode must be none, marriage or qmx")
        if (self.confluence_mode != "none"
                and self.confirmation != "breakout_pullback"):
            raise ValueError(
                "trendline confluence requires breakout_pullback confirmation")
        if self.base_minutes <= 0 or self.setup_minutes < self.base_minutes:
            raise ValueError("setup timeframe must be >= base timeframe")
        if self.setup_minutes % self.base_minutes:
            raise ValueError("setup timeframe must be a multiple of base timeframe")
        if self.max_touches < 1:
            raise ValueError("max_touches must be positive")


def _true_range(bar, prev_close):
    if prev_close is None:
        return bar["high"] - bar["low"]
    return max(
        bar["high"] - bar["low"],
        abs(bar["high"] - prev_close),
        abs(bar["low"] - prev_close),
    )


def _atr_series(candles, period):
    values = []
    window = []
    prev_close = None
    for bar in candles:
        tr = _true_range(bar, prev_close)
        prev_close = bar["close"]
        window.append(tr)
        if len(window) > period:
            window.pop(0)
        values.append(sum(window) / len(window) if window else None)
    return values


def _resample_with_end_index(candles, minutes):
    """Resample while retaining the last base index of each closed bucket."""

    buckets = []
    active_key = None
    active = []
    for index, bar in enumerate(candles):
        epoch_minute = int(_parse_time(bar["time"]).timestamp() // 60)
        key = (epoch_minute // minutes) * minutes
        if active_key is not None and key != active_key:
            buckets.append((active_key, active))
            active = []
        active_key = key
        active.append((index, bar))
    if active:
        buckets.append((active_key, active))

    out = []
    end_indices = []
    for key, group in buckets:
        rows = [item[1] for item in group]
        out.append({
            "time": datetime.fromtimestamp(
                key * 60, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": rows[0]["open"],
            "high": max(row["high"] for row in rows),
            "low": min(row["low"] for row in rows),
            "close": rows[-1]["close"],
        })
        end_indices.append(group[-1][0])
    return out, end_indices


class MalaysianSNRV2Signal:
    """Stateful causal signal generator for one family and one entry mode."""

    def __init__(self, config: MalaysianSNRV2Config):
        self.config = config
        self._candles = None
        self._signals = None
        self._setups = None
        self._stats = None
        self._events = None

    @staticmethod
    def _zone_mid(zone):
        return (zone["lower"] + zone["upper"]) / 2.0

    def _trendline_config(self):
        return TrendlineConfluenceConfig(
            lookback_bars=self.config.trendline_lookback_bars,
            pivot_radius=self.config.trendline_pivot_radius,
            min_anchor_gap_bars=self.config.trendline_min_anchor_gap_bars,
            spacing_tolerance=self.config.trendline_spacing_tolerance,
            price_tolerance_atr=self.config.trendline_price_tolerance_atr,
            line_kind=self.config.trendline_kind,
        )

    def _new_zone(self, family, direction, prev, cur, atr, created_i,
                  created_setup_i):
        # The visual contract marks the close/open transition precisely.  ATR
        # is only a small execution tolerance, never the definition of SNR.
        level_a = float(prev["close"])
        level_b = float(cur["open"])
        pad = max(
            float(self.config.minimum_line_buffer),
            float(atr or 0.0) * self.config.line_buffer_atr,
        )
        return {
            "origin_family": family,
            "entry_family": family,
            "direction": int(direction),
            "original_direction": int(direction),
            "lower": min(level_a, level_b) - pad,
            "upper": max(level_a, level_b) + pad,
            "line": (level_a + level_b) / 2.0,
            "created_i": int(created_i),
            "created_setup_i": int(created_setup_i),
            "touches": 0,
            "fresh": True,
            "flipped": False,
            "active": True,
            "in_touch": False,
            "pending": None,
            "last_signal_i": None,
        }

    def _candidate_zones(self, setup, setup_atr, end_indices):
        by_end = defaultdict(list)
        for j in range(1, len(setup)):
            prev, cur = setup[j - 1], setup[j]
            atr = setup_atr[j]
            created_i = end_indices[j]

            if self.config.entry_family in ("classic", "flip"):
                direction = 0
                if _bear(prev) and _bull(cur):
                    direction = 1
                elif _bull(prev) and _bear(cur):
                    direction = -1
                if direction:
                    by_end[created_i].append(self._new_zone(
                        "classic", direction, prev, cur, atr, created_i, j))

            if self.config.entry_family in ("gap", "flip"):
                body = abs(cur["close"] - cur["open"])
                candle_range = cur["high"] - cur["low"]
                impulse = (
                    atr and atr > 0 and body >= self.config.momentum_atr * atr
                    and candle_range > 0
                    and body / candle_range >= self.config.momentum_body_fraction
                )
                if impulse:
                    direction = 1 if _bull(cur) else (-1 if _bear(cur) else 0)
                    if direction:
                        by_end[created_i].append(self._new_zone(
                            "gap", direction, prev, cur, atr, created_i, j))
        return by_end

    def _entry_family_matches(self, zone):
        return zone["entry_family"] == self.config.entry_family

    @staticmethod
    def _intersects(bar, zone):
        return bar["high"] >= zone["lower"] and bar["low"] <= zone["upper"]

    @staticmethod
    def _full_body_break(bar, zone):
        if zone["direction"] == 1:
            return _body_high(bar) < zone["lower"]
        return _body_low(bar) > zone["upper"]

    def _touch_features(self, bar, zone):
        direction = zone["direction"]
        candle_range = bar["high"] - bar["low"]
        if direction == 1:
            wick = _body_low(bar) - bar["low"]
            wick_only = _body_low(bar) >= zone["upper"]
            rejected = _bull(bar) and bar["close"] > zone["upper"]
            touch_extreme = bar["low"]
        else:
            wick = bar["high"] - _body_high(bar)
            wick_only = _body_high(bar) <= zone["lower"]
            rejected = _bear(bar) and bar["close"] < zone["lower"]
            touch_extreme = bar["high"]
        wick_quality = (
            candle_range > 0 and wick / candle_range >= self.config.wick_fraction)
        return {
            "wick_only": wick_only,
            "rejected": rejected,
            "wick_quality": wick_quality,
            "touch_extreme": touch_extreme,
        }

    def _arm_confirmation(self, zone, candles, atr, i, features, stats, events):
        lookback = self.config.structure_lookback
        start = max(0, i - lookback)
        prior = candles[start:i]
        if not prior:
            stats["CONFIRM_NO_PRIOR_STRUCTURE"] += 1
            return
        direction = zone["direction"]
        marriage = None
        if self.config.confluence_mode == "marriage":
            marriage = find_trendline_confluence(
                candles, i, direction, zone["line"], atr,
                config=self._trendline_config(),
                require_engulfing=False,
            )
            if marriage is None:
                stats["MARRIAGE_FILTERED"] += 1
                return
            stats["MARRIAGE_CONFLUENCE"] += 1
        structure = (
            max(row["high"] for row in prior)
            if direction == 1 else min(row["low"] for row in prior)
        )
        zone["pending"] = {
            "state": "wait_break",
            "direction": direction,
            "touch_i": i,
            "touch_extreme": features["touch_extreme"],
            "structure": structure,
            "break_i": None,
            "marriage": marriage,
        }
        stats["CONFIRM_ARMED"] += 1
        events.append({"i": i, "event": "CONFIRM_ARMED",
                       "family": zone["entry_family"], "dir": direction})

    def _advance_confirmation(self, zone, candles, atr, i, stats, events):
        pending = zone.get("pending")
        if not pending or i <= pending["touch_i"]:
            return None
        if i - pending["touch_i"] > self.config.confirmation_expiry_bars:
            zone["pending"] = None
            stats["CONFIRM_EXPIRED"] += 1
            return None

        bar = candles[i]
        direction = pending["direction"]
        if pending["state"] == "wait_break":
            broken = (
                bar["close"] > pending["structure"]
                if direction == 1 else bar["close"] < pending["structure"]
            )
            if broken:
                pending["state"] = "wait_pullback"
                pending["break_i"] = i
                stats["STRUCTURE_BREAK"] += 1
                events.append({"i": i, "event": "STRUCTURE_BREAK",
                               "family": zone["entry_family"], "dir": direction})
            return None

        if i <= pending["break_i"]:
            return None
        tolerance = max(
            self.config.minimum_line_buffer,
            float(atr or 0.0) * self.config.pullback_tolerance_atr,
        )
        line = pending["structure"]
        touched = bar["low"] <= line + tolerance and bar["high"] >= line - tolerance
        rejected = (
            touched and _bull(bar) and bar["close"] >= line
            if direction == 1
            else touched and _bear(bar) and bar["close"] <= line
        )
        if not rejected:
            return None
        qmx = None
        if self.config.confluence_mode == "qmx":
            qmx = find_trendline_confluence(
                candles, i, direction, line, atr,
                config=self._trendline_config(),
                require_engulfing=True,
            )
            if qmx is None:
                stats["QMX_FILTERED"] += 1
                return None
            stats["QMX_CONFLUENCE"] += 1
        stats["QML_CONFIRMED"] += 1
        stats["PULLBACK_CONFIRMED"] += 1
        events.append({
            "i": i, "event": "QML_CONFIRMED",
            "family": zone["entry_family"], "dir": direction,
            "level": line,
        })
        events.append({"i": i, "event": "PULLBACK_CONFIRMED",
                       "family": zone["entry_family"], "dir": direction})
        result = {
            **zone,
            "signal_i": i,
            "signal_mode": "breakout_pullback",
            "touch_extreme": pending["touch_extreme"],
            "confirmation_line": line,
            "qml_level": line,
            "qml_confirmed": True,
            "marriage_confluence": pending.get("marriage"),
            "qmx_confluence": qmx,
        }
        zone["pending"] = None
        zone["last_signal_i"] = i
        return result

    @staticmethod
    def _dedupe_add(active, zone, stats):
        midpoint = (zone["lower"] + zone["upper"]) / 2.0
        width = max(zone["upper"] - zone["lower"], 1e-9)
        for existing in active:
            if not existing["active"]:
                continue
            if (existing["entry_family"] == zone["entry_family"] and
                    existing["direction"] == zone["direction"] and
                    abs((existing["lower"] + existing["upper"]) / 2.0 - midpoint)
                    <= width):
                stats["DUPLICATE_ZONE_SKIPPED"] += 1
                return
        active.append(zone)
        stats["ZONE_CREATED"] += 1
        stats[f"ZONE_CREATED_{zone['entry_family'].upper()}"] += 1

    def _build(self, candles, ind):
        del ind  # all required state is reconstructed causally from OHLC
        setup, end_indices = _resample_with_end_index(
            candles, self.config.setup_minutes)
        setup_atr = _atr_series(setup, self.config.atr_period)
        base_atr = _atr_series(candles, self.config.atr_period)
        additions = self._candidate_zones(setup, setup_atr, end_indices)

        signals = [0] * len(candles)
        setups = [None] * len(candles)
        active = []
        stats = Counter()
        events = []
        max_age_base = (
            self.config.max_age_setup_bars * self.config.setup_minutes
            // self.config.base_minutes)

        for i, bar in enumerate(candles):
            eligible = []
            for zone in active:
                if not zone["active"] or i <= zone["created_i"]:
                    continue
                if i - zone["created_i"] > max_age_base:
                    zone["active"] = False
                    zone["pending"] = None
                    stats["ZONE_EXPIRED"] += 1
                    continue

                if self._full_body_break(bar, zone):
                    stats["FULL_BODY_BREAK"] += 1
                    events.append({"i": i, "event": "FULL_BODY_BREAK",
                                   "family": zone["entry_family"],
                                   "dir": zone["direction"]})
                    if self.config.entry_family == "flip":
                        zone["direction"] *= -1
                        zone["entry_family"] = "flip"
                        zone["flipped"] = True
                        zone["fresh"] = True
                        zone["touches"] = 0
                        zone["in_touch"] = False
                        zone["pending"] = None
                        zone["created_i"] = i
                        stats["ZONE_FLIPPED"] += 1
                    else:
                        zone["active"] = False
                        zone["pending"] = None
                    continue

                if (self.config.confirmation == "breakout_pullback" and
                        self._entry_family_matches(zone)):
                    confirmed = self._advance_confirmation(
                        zone, candles, base_atr[i], i, stats, events)
                    if confirmed is not None:
                        eligible.append(confirmed)

                intersects = self._intersects(bar, zone)
                if not intersects:
                    zone["in_touch"] = False
                    continue
                if zone["in_touch"]:
                    stats["TOUCH_CONTINUATION_BAR"] += 1
                    continue

                zone["in_touch"] = True
                zone["touches"] += 1
                zone["fresh"] = False
                stats["TOUCH_EPISODE"] += 1
                stats[f"TOUCH_{zone['touches']}"] += 1
                features = self._touch_features(bar, zone)
                stats["WICK_ONLY_TOUCH" if features["wick_only"]
                      else "BODY_TOUCH"] += 1
                if features["rejected"]:
                    stats["DIRECTIONAL_REJECTION"] += 1
                if features["wick_quality"]:
                    stats["WICK_QUALITY_PASS"] += 1

                valid = (
                    self._entry_family_matches(zone)
                    and zone["touches"] <= self.config.max_touches
                    and features["wick_only"]
                    and features["rejected"]
                    and features["wick_quality"]
                )
                if valid and self.config.confirmation == "direct":
                    eligible.append({
                        **zone,
                        "signal_i": i,
                        "signal_mode": "direct",
                        "touch_extreme": features["touch_extreme"],
                    })
                    zone["last_signal_i"] = i
                    stats["DIRECT_REJECTION_ELIGIBLE"] += 1
                elif valid:
                    self._arm_confirmation(
                        zone, candles, base_atr[i], i, features, stats, events)

                if zone["touches"] >= self.config.max_touches and not zone["pending"]:
                    zone["active"] = False
                    stats["TOUCH_LIMIT_REACHED"] += 1

            if eligible:
                directions = {item["direction"] for item in eligible}
                if len(directions) > 1:
                    stats["AMBIGUOUS_OPPOSING_SIGNALS"] += 1
                    events.append({"i": i, "event": "AMBIGUOUS_OPPOSING_SIGNALS"})
                else:
                    direction = directions.pop()
                    chosen = sorted(
                        eligible,
                        key=lambda item: (
                            item["entry_family"] == "flip",
                            -item["touches"],
                            item["created_i"],
                        ),
                        reverse=True,
                    )[0]
                    signals[i] = direction
                    setups[i] = chosen
                    stats["SIGNAL"] += 1
                    stats["SIGNAL_BUY" if direction == 1 else "SIGNAL_SELL"] += 1
                    stats[f"SIGNAL_{chosen['entry_family'].upper()}"] += 1

            # A setup candle becomes available only after its base-timeframe
            # close.  Adding zones after processing this index prevents the
            # creation candle from touching or confirming its own zone.
            for zone in additions.get(i, ()):  # causal availability boundary
                self._dedupe_add(active, zone, stats)

            if len(active) > 512:
                active = [zone for zone in active if zone["active"]][-384:]

        stats["SETUP_BARS"] = len(setup)
        stats["BASE_BARS"] = len(candles)
        return signals, setups, dict(stats), events

    def _ensure(self, candles, ind):
        if self._candles is not candles:
            self._candles = candles
            (self._signals, self._setups,
             self._stats, self._events) = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def sltp(self, rr):
        rr = float(rr)

        def calculate(candles, ind, i, direction, entry, atr):
            self._ensure(candles, ind)
            setup = self._setups[i]
            if not setup:
                return None
            buffer = max(
                self.config.minimum_line_buffer,
                float(atr or 0.0) * self.config.stop_buffer_atr,
            )
            if direction == 1:
                sl = min(setup["lower"], setup["touch_extreme"]) - buffer
                risk = entry - sl
                return None if risk <= 0 else (sl, entry + rr * risk)
            sl = max(setup["upper"], setup["touch_extreme"]) + buffer
            risk = sl - entry
            return None if risk <= 0 else (sl, entry - rr * risk)

        return calculate

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return dict(self._stats)

    def events(self, candles, ind) -> list[dict]:
        self._ensure(candles, ind)
        return list(self._events)

    def config_dict(self):
        return asdict(self.config)


def variant_configs(base_minutes=60, setup_minutes=240) -> dict[str, MalaysianSNRV2Config]:
    """Canonical V2 competitors.  Families never share a result bucket."""

    common = {"base_minutes": base_minutes, "setup_minutes": setup_minutes}
    return {
        "classic_direct": MalaysianSNRV2Config(
            **common, entry_family="classic", confirmation="direct"),
        "gap_direct": MalaysianSNRV2Config(
            **common, entry_family="gap", confirmation="direct"),
        "flip_direct": MalaysianSNRV2Config(
            **common, entry_family="flip", confirmation="direct"),
        "classic_confirmed": MalaysianSNRV2Config(
            **common, entry_family="classic", confirmation="breakout_pullback"),
        "gap_confirmed": MalaysianSNRV2Config(
            **common, entry_family="gap", confirmation="breakout_pullback"),
        "flip_confirmed": MalaysianSNRV2Config(
            **common, entry_family="flip", confirmation="breakout_pullback"),
    }


def signal_indices(engine: MalaysianSNRV2Signal, candles, ind) -> Iterable[int]:
    """Small diagnostic helper used by tests and visual spot-check tooling."""

    for i in range(len(candles)):
        if engine.signal(candles, ind, i):
            yield i
