"""replay.py - orchestrates the causal shadow replay over real H4 bars.

Design (see docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md for the full rationale):

- Bars are processed in strict ascending bar_epoch order (dataset.load_bars
  already enforces and verifies this; this module re-checks it defensively
  on whatever sequence it is given, since a caller could in principle pass a
  perturbed sequence - see the "out-of-order" and "duplicate" robustness
  tests).
- The decision timestamp assigned to each event is the bar's CLOSE time
  (bar_open + 4h), never its open time: the bar's own close/features are
  only knowable once it has actually closed.
- Only information already present at or before that close is ever read:
  baseline_signal.classify() reads only already-causal, already-audited
  columns of the current row; nothing from a later row is ever consulted.
- Nothing here calls contract.build_event with any key outside the
  documented whitelist in phase5d_shadow_engine_v1.contract, so a poisoned
  "future" key could not leak into a decision even if dataset.load_bars
  somehow produced one (see test_phase5e: future-field invariance).
- Once an event is appended to the shadow log, nothing in this module ever
  rewrites it: replay() returns a fresh list every call; persistence (if
  requested) always goes through shadow_mode.append_chain, which is
  append-only by construction (inherited from Phase 5D, unmodified).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from phase5d_shadow_engine_v1 import contract, registry_lookup, shadow_mode

from . import baseline_signal
from .dataset import BAR_SECONDS

CAUSAL_OK = "CAUSAL_OK"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
ORDER_VIOLATION = "ORDER_VIOLATION"


class ReplayOrderError(RuntimeError):
    pass


def _bar_close_timestamp(row: dict[str, Any]) -> str:
    open_dt = datetime.fromisoformat(row["bar_open_utc"].replace("Z", "+00:00"))
    if open_dt.tzinfo is None:
        raise ValueError(f"bar_open_utc has no timezone: {row['bar_open_utc']!r}")
    close_dt = open_dt.astimezone(timezone.utc) + timedelta(seconds=BAR_SECONDS)
    return close_dt.isoformat().replace("+00:00", "Z")


def _scenarios_for(raw_signal: str) -> tuple[list[str], list[str], list[str]]:
    """Return (observed_conditions, alternative_scenarios, invalidations).
    Purely descriptive text - never a prediction, never a probability,
    never used to alter a decision once recorded.

    Wording update (Phase 5E extension, 2026-10-20): relabelled from generic
    "breakout/breakdown" language to the resistance/support/liquidity
    vocabulary the mission's SE/ALLORA questions use (XAUUSD resistance
    break, failed break, contrary liquidity). The underlying rule, the
    strictly-prior N=20 window and every numeric comparison are UNCHANGED -
    only the natural-language labels attached to the same classification
    are different. event_id is derived from generator hash + causal
    timestamp + symbol/timeframe + candidate_actions + data_quality (see
    phase5d_shadow_engine_v1.contract.build_event), never from these text
    fields, so this relabelling does not change any event's identity, only
    its to_dict() payload - the persisted shadow log was regenerated after
    this change (see docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md addendum)."""
    if raw_signal == baseline_signal.BUY:
        return (
            ["price_closes_above_the_prior_20_bar_resistance_range_high"],
            ["resistance_break_confirmed_continuation",
             "resistance_break_fails_price_returns_inside_the_range",
             "contrary_sell_side_liquidity_appears_in_a_later_bar"],
            ["price_closes_back_below_the_broken_resistance_level_in_a_later_bar "
             "(observational note only, never used to revise this record)"],
        )
    if raw_signal == baseline_signal.SELL:
        return (
            ["price_closes_below_the_prior_20_bar_support_range_low"],
            ["support_break_confirmed_continuation",
             "support_break_fails_price_returns_inside_the_range",
             "contrary_buy_side_liquidity_appears_in_a_later_bar"],
            ["price_closes_back_above_the_broken_support_level_in_a_later_bar "
             "(observational note only, never used to revise this record)"],
        )
    if raw_signal == "BOTH":
        return (
            ["price_closes_above_the_prior_resistance_and_below_the_prior_support_in_the_same_bar"],
            ["wide_bar_resolves_through_resistance", "wide_bar_resolves_through_support",
             "range_reasserts_on_the_next_bar"],
            [],
        )
    if raw_signal == baseline_signal.NONE_SIGNAL:
        return (
            ["price_remains_inside_the_established_support_resistance_range"],
            ["range_continuation", "future_resistance_or_support_break_either_direction"],
            [],
        )
    return (["insufficient_warmup_history_for_the_prior_20_bar_support_resistance_range"], [], [])


def build_fixture(row: dict[str, Any], raw_signal: str, evidence: list[str]) -> tuple[dict[str, Any], str]:
    """Return (fixture_for_phase5d_contract, replay_causal_status). ``raw_signal``
    and ``evidence`` come from baseline_signal.classify_sequence(), computed
    once for the whole ordered run so the trailing window stays causal."""
    observed, alternatives, invalidations = _scenarios_for(raw_signal)

    causal_status = INSUFFICIENT_DATA if raw_signal == baseline_signal.INSUFFICIENT_HISTORY else CAUSAL_OK
    data_quality = "INVALID" if row.get("close") is None else "VALID"
    if causal_status == INSUFFICIENT_DATA:
        data_quality = "INVALID"  # fail closed: warmup rows are never treated as a tradeable VALID event

    candidate_actions = []
    if raw_signal == "BOTH":
        candidate_actions = [
            {"strategy_id": baseline_signal.SIGNAL_STRATEGY_ID, "proposed_side": "BUY",
             "available_evidence": [baseline_signal.EVIDENCE_POINTER_BUY]},
            {"strategy_id": baseline_signal.SIGNAL_STRATEGY_ID, "proposed_side": "SELL",
             "available_evidence": [baseline_signal.EVIDENCE_POINTER_SELL]},
        ]
    elif raw_signal in (baseline_signal.BUY, baseline_signal.SELL):
        candidate_actions = [
            {"strategy_id": baseline_signal.SIGNAL_STRATEGY_ID, "proposed_side": raw_signal,
             "available_evidence": evidence},
        ]
    # NONE_SIGNAL and INSUFFICIENT_HISTORY: confirmed-empty candidate list (we looked, there is nothing)

    fixture = {
        "causal_timestamp": _bar_close_timestamp(row),
        "symbol": "XAUUSD",
        "timeframe": "H4",
        "market_state": {
            "close": row.get("close"), "atr": row.get("atr"),
            "session": row.get("session"), "hour_utc": row.get("hour_utc"),
            "day_of_week": row.get("day_of_week"),
        },
        "observed_conditions": observed,
        "alternative_scenarios": alternatives,
        "invalidations": invalidations,
        "available_evidence": evidence,
        "calibration_status": "UNKNOWN",
        "data_quality": data_quality,
        "candidate_actions": candidate_actions,
    }
    return fixture, causal_status


def replay(rows: list[dict[str, Any]], registry_status: dict[str, str] | None = None,
           enforce_order: bool = True) -> list[dict[str, Any]]:
    """Deterministic, pure (aside from reading the registry snapshot once
    up front, mirroring Phase 5D's own I/O boundary) replay over ``rows``.
    Returns one record per row: {"bar_epoch", "decision_event",
    "baseline_raw_signal", "replay_causal_status"}.
    """
    registry_status = registry_status if registry_status is not None else registry_lookup.load_registry_status()

    if enforce_order:
        epochs = [r["bar_epoch"] for r in rows]
        if epochs != sorted(epochs):
            raise ReplayOrderError("rows are not in strict ascending bar_epoch order")
        if len(set(epochs)) != len(epochs):
            raise ReplayOrderError("duplicate bar_epoch in rows")

    signals = baseline_signal.classify_sequence(rows)
    out = []
    for row, (raw_signal, evidence) in zip(rows, signals):
        fixture, causal_status = build_fixture(row, raw_signal, evidence)
        event = contract.build_event(fixture, registry_status)
        out.append({
            "bar_epoch": row["bar_epoch"],
            "decision_event": event,
            "baseline_raw_signal": raw_signal,
            "replay_causal_status": causal_status,
        })
    return out


def persist(records: list[dict[str, Any]], log_path: Path) -> list[dict[str, Any]]:
    """Append every record's DecisionEvent to the hash-chained shadow log
    (Phase 5D's append-only shadow_mode.append_chain, unmodified)."""
    events = [r["decision_event"] for r in records]
    return shadow_mode.append_chain(events, log_path)
