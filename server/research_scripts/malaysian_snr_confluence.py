"""Causal body-anchored trendline confluence for Malaysian SNR research.

The implementation follows the visual source contract:

* trendline anchors are candle bodies, not wicks;
* resistance anchors are bullish bodies, support anchors bearish bodies;
* two completed, homologous swing anchors define a ray to the right;
* no intervening candle may close through that ray;
* the candidate is the next, approximately equally spaced contact where the
  projected trendline meets a QML/SNR level;
* QMX additionally requires a directional body engulfing at the crossing.

Numerical tolerances are research parameters because the source diagrams do
not quantify "same point" or "equally spaced".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math


def _body_low(bar):
    return min(float(bar["open"]), float(bar["close"]))


def _body_high(bar):
    return max(float(bar["open"]), float(bar["close"]))


def _bullish(bar):
    return float(bar["close"]) > float(bar["open"])


def _bearish(bar):
    return float(bar["close"]) < float(bar["open"])


def directional_engulfing(candles, index, direction):
    if index < 1:
        return False
    previous, current = candles[index - 1], candles[index]
    body_engulfs = (
        _body_low(current) <= _body_low(previous)
        and _body_high(current) >= _body_high(previous)
    )
    return body_engulfs and (
        _bullish(current) if direction == 1 else _bearish(current))


@dataclass(frozen=True)
class TrendlineConfluenceConfig:
    lookback_bars: int = 96
    pivot_radius: int = 1
    min_anchor_gap_bars: int = 3
    spacing_tolerance: float = 0.75
    price_tolerance_atr: float = 0.20
    line_kind: str = "directional"  # directional | any

    def __post_init__(self):
        if self.lookback_bars < 8:
            raise ValueError("lookback_bars must be at least 8")
        if self.pivot_radius < 1:
            raise ValueError("pivot_radius must be positive")
        if self.min_anchor_gap_bars < 2:
            raise ValueError("min_anchor_gap_bars must be at least 2")
        if not 0 <= self.spacing_tolerance <= 2.0:
            raise ValueError("spacing_tolerance outside [0, 2]")
        if self.price_tolerance_atr < 0:
            raise ValueError("price_tolerance_atr must be non-negative")
        if self.line_kind not in ("directional", "any"):
            raise ValueError("line_kind must be directional or any")

    def to_dict(self):
        return asdict(self)


def _pivot_indices(candles, end_index, config, kind):
    radius = config.pivot_radius
    first = max(radius, end_index - config.lookback_bars)
    last = end_index - radius
    pivots = []
    for index in range(first, last):
        bar = candles[index]
        if kind == "support":
            if not _bearish(bar):
                continue
            value = _body_low(bar)
            neighbor_values = [
                _body_low(candles[j])
                for j in range(index - radius, index + radius + 1)
                if j != index
            ]
            if all(value < neighbor for neighbor in neighbor_values):
                pivots.append((index, value))
        else:
            if not _bullish(bar):
                continue
            value = _body_high(bar)
            neighbor_values = [
                _body_high(candles[j])
                for j in range(index - radius, index + radius + 1)
                if j != index
            ]
            if all(value > neighbor for neighbor in neighbor_values):
                pivots.append((index, value))
    return pivots


def _candidate(candles, signal_index, level, atr, direction, kind,
               anchor_a, anchor_b, config):
    index_a, price_a = anchor_a
    index_b, price_b = anchor_b
    anchor_gap = index_b - index_a
    signal_gap = signal_index - index_b
    if anchor_gap < config.min_anchor_gap_bars or signal_gap < 1:
        return None
    spacing_ratio = signal_gap / anchor_gap
    if abs(spacing_ratio - 1.0) > config.spacing_tolerance:
        return None

    slope = (price_b - price_a) / anchor_gap
    line_at_signal = price_a + slope * (signal_index - index_a)
    tolerance = max(1e-9, float(atr or 0.0) * config.price_tolerance_atr)
    level_error = abs(line_at_signal - float(level))
    if level_error > tolerance:
        return None
    current = candles[signal_index]
    if not (float(current["low"]) <= line_at_signal + tolerance
            and float(current["high"]) >= line_at_signal - tolerance):
        return None

    for index in range(index_a + 1, signal_index):
        line = price_a + slope * (index - index_a)
        close = float(candles[index]["close"])
        if kind == "support" and close < line - tolerance:
            return None
        if kind == "resistance" and close > line + tolerance:
            return None

    return {
        "kind": kind,
        "anchor_a_i": index_a,
        "anchor_a_price": price_a,
        "anchor_b_i": index_b,
        "anchor_b_price": price_b,
        "anchor_gap_bars": anchor_gap,
        "signal_gap_bars": signal_gap,
        "spacing_ratio": round(spacing_ratio, 6),
        "slope_per_bar": slope,
        "line_at_signal": line_at_signal,
        "level": float(level),
        "level_error_atr": level_error / max(float(atr or 0.0), 1e-9),
        "engulfing": directional_engulfing(candles, signal_index, direction),
    }


def find_trendline_confluence(candles, signal_index, direction, level, atr,
                              config=None, require_engulfing=False):
    """Return the best causal trendline/QML crossing, or ``None``.

    Only bars at or before ``signal_index`` are read.  A pivot that would need
    a future bar for confirmation is excluded by construction.
    """
    config = config or TrendlineConfluenceConfig()
    if signal_index < config.pivot_radius * 2 + config.min_anchor_gap_bars:
        return None
    directional_kind = "support" if int(direction) == 1 else "resistance"
    kinds = (directional_kind,) if config.line_kind == "directional" else (
        "support", "resistance")
    candidates = []
    for kind in kinds:
        pivots = _pivot_indices(candles, signal_index, config, kind)
        for left in range(len(pivots) - 1):
            for right in range(left + 1, len(pivots)):
                candidate = _candidate(
                    candles, signal_index, level, atr, direction, kind,
                    pivots[left], pivots[right], config)
                if candidate is None:
                    continue
                if require_engulfing and not candidate["engulfing"]:
                    continue
                # Prefer the most literal drawing: closest intersection,
                # closest equal spacing, then the freshest second anchor.
                candidate["score"] = (
                    candidate["level_error_atr"]
                    + abs(candidate["spacing_ratio"] - 1.0)
                    + 1.0 / max(1, candidate["anchor_b_i"] + 1)
                )
                candidates.append(candidate)
    if not candidates:
        return None
    best = min(candidates, key=lambda item: item["score"])
    if not math.isfinite(best["score"]):
        return None
    return best
