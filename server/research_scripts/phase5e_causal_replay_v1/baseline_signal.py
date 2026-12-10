"""baseline_signal.py - a single, fixed, pre-registered synthetic rule used
ONLY to give Phase 5E's causal replay a non-trivial, deterministic signal
stream to validate the Phase 5D engine against real bars at scale.

This is explicitly **not** a NEXUS canonical strategy. Its strategy_id
(SIGNAL_STRATEGY_ID below) is deliberately absent from
contracts/strategy-registry.json, so registry_lookup.classify() correctly
resolves every candidate action built from it to ORPHAN_STRATEGY. That is
the intended, honest behaviour: this replay validates that the Phase 5D
authorization gate holds at scale on real data, not that this rule has any
trading edge.

Design note (recorded for transparency - see
docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md, "baseline design"): an earlier draft
of this module tried to reuse market_state_dataset_v1.csv's own
``dist_from_rolling_high_atr``/``dist_from_rolling_low_atr`` columns as a
breakout proxy. Direct inspection of all 4790 non-warmup rows showed that
column's rolling window includes the *current* bar, so the distance is
<= 0 (resp. >= 0) by construction and the proposed rule would have fired
on exactly zero bars in three years of data - a real, measured null result
discovered before shipping, not a hidden one. Those columns describe where
the current bar sits within its own window (a regime feature), not whether
it just broke a *prior*, strictly-past window - a different question. This
module therefore computes its own trailing window directly from the raw
closes in xauusd_h4_bars.csv, which is simple enough (``max()``/``min()``
over a strictly-prior slice) to audit by direct inspection and carries no
risk of silently reimplementing any protection or strategy logic: it is a
textbook Donchian(20) breakout, nothing more.

N=20 is reused, not invented: the same lookback is already frozen for the
market_state_dataset_v1.csv feature set (directional_efficiency,
trend_persistence_bars, dist_from_rolling_high/low_atr,
position_in_rolling_range - see
vault/01-Trading/_phase4_artifacts/phase5_market_state_dataset_schema.md).
"""
from __future__ import annotations

from collections import deque
from typing import Any, Iterable

SIGNAL_STRATEGY_ID = "REPLAY_SYNTHETIC_RANGE_BREAKOUT_V1"

BUY, SELL, NONE_SIGNAL, INSUFFICIENT_HISTORY, BOTH = "BUY", "SELL", "NONE", "INSUFFICIENT_HISTORY", "BOTH"

EVIDENCE_POINTER_BUY = "xauusd_h4_bars.csv#close_above_strict_prior20_high"
EVIDENCE_POINTER_SELL = "xauusd_h4_bars.csv#close_below_strict_prior20_low"

WINDOW_N = 20


def classify_sequence(rows: Iterable[dict[str, Any]]) -> list[tuple[str, list[str]]]:
    """Stream rows in ascending time order; return one (raw_signal,
    evidence_pointers) per row, in the same order.

    Causal by construction: at the moment row i is classified, ``window``
    contains only the closes of rows strictly before i (it is appended to
    only *after* classifying the current row). Row i's own close is never
    part of the comparison window used to judge row i.
    """
    window: deque[float] = deque(maxlen=WINDOW_N)
    out: list[tuple[str, list[str]]] = []
    for row in rows:
        close = row.get("close")
        if close is None or len(window) < WINDOW_N:
            out.append((INSUFFICIENT_HISTORY, []))
        else:
            prior_high = max(window)
            prior_low = min(window)
            is_buy = close > prior_high
            is_sell = close < prior_low
            if is_buy and is_sell:
                out.append((BOTH, [EVIDENCE_POINTER_BUY, EVIDENCE_POINTER_SELL]))
            elif is_buy:
                out.append((BUY, [EVIDENCE_POINTER_BUY]))
            elif is_sell:
                out.append((SELL, [EVIDENCE_POINTER_SELL]))
            else:
                out.append((NONE_SIGNAL, []))
        if close is not None:
            window.append(close)
    return out
