"""arbiter.py - deterministic offline arbiter over CandidateAction records.

No optimized thresholds, no invented probabilities. Evidence sufficiency is
judged structurally (an empty list vs a non-empty list), never by a numeric
score. The only inputs are: data quality, each candidate's registry-derived
authorization status, its invalidation flag, its proposed side and whether
it carries any recorded evidence at all.
"""
from __future__ import annotations

from .contract import CandidateAction, BUY, SELL, WAIT, NO_TRADE, UNKNOWN
from . import registry_lookup

REASON_INVALID_DATA = "INVALID_DATA"
REASON_NO_CANDIDATES_UNKNOWN = "CANDIDATE_ACTIONS_FIELD_ABSENT_UNKNOWN"
REASON_NO_CANDIDATES_CONFIRMED_EMPTY = "NO_CANDIDATE_ACTIONS_CONFIRMED_EMPTY"
REASON_ORPHAN_ONLY = "ORPHAN_STRATEGIES_ONLY"
REASON_ALL_INVALIDATED = "ALL_EXECUTABLE_CANDIDATES_INVALIDATED"
REASON_OBSERVATION_ONLY = "ALL_CANDIDATES_OBSERVATION_ONLY"
REASON_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
REASON_BUY_SELL_CONFLICT = "BUY_SELL_CONFLICT"
REASON_SINGLE_SIDE = "SINGLE_SIDE_EXECUTABLE_EVIDENCED"
REASON_UNRECOGNISED_SIDE = "UNRECOGNISED_OR_UNKNOWN_SIDE_VALUE"

AUTH_BLOCKED_INVALID_DATA = "BLOCKED_INVALID_DATA"
AUTH_NO_CANDIDATES_UNKNOWN = "NO_CANDIDATES_DATA_UNKNOWN"
AUTH_NO_CANDIDATES_CONFIRMED_EMPTY = "NO_CANDIDATES_CONFIRMED_EMPTY"
AUTH_ORPHAN_ONLY = "ORPHAN_STRATEGIES_ONLY"
AUTH_OBSERVATION_ONLY = "OBSERVATION_ONLY"
AUTH_EXECUTABLE_PRESENT = "EXECUTABLE_CANDIDATES_PRESENT"

_VALID_SIDES = frozenset({BUY, SELL})


def arbitrate(candidate_actions: tuple[CandidateAction, ...], data_quality: str,
              candidate_actions_known: bool) -> tuple[str, str, str]:
    """Return (hypothetical_decision, decision_reason, authorization_status).

    Pure and deterministic: same arguments always produce the same result.
    """
    if data_quality == "INVALID":
        return NO_TRADE, REASON_INVALID_DATA, AUTH_BLOCKED_INVALID_DATA

    if not candidate_actions:
        if not candidate_actions_known:
            return NO_TRADE, REASON_NO_CANDIDATES_UNKNOWN, AUTH_NO_CANDIDATES_UNKNOWN
        return NO_TRADE, REASON_NO_CANDIDATES_CONFIRMED_EMPTY, AUTH_NO_CANDIDATES_CONFIRMED_EMPTY

    non_orphan = [a for a in candidate_actions
                  if a.authorization_status != registry_lookup.ORPHAN_STRATEGY]
    if not non_orphan:
        return NO_TRADE, REASON_ORPHAN_ONLY, AUTH_ORPHAN_ONLY

    executable = [a for a in non_orphan
                  if a.authorization_status == registry_lookup.AUTHORIZED_EXECUTABLE
                  and not a.invalidated]
    if not executable:
        invalidated_executable = [
            a for a in non_orphan
            if a.authorization_status == registry_lookup.AUTHORIZED_EXECUTABLE and a.invalidated
        ]
        if invalidated_executable:
            return WAIT, REASON_ALL_INVALIDATED, AUTH_OBSERVATION_ONLY
        return WAIT, REASON_OBSERVATION_ONLY, AUTH_OBSERVATION_ONLY

    # "Evidence" must be a confirmed, non-empty list - UNKNOWN or an absent
    # field is treated the same as no evidence (fail closed, never guessed).
    evidenced = [a for a in executable
                 if isinstance(a.available_evidence, list) and len(a.available_evidence) > 0]
    if not evidenced:
        return WAIT, REASON_INSUFFICIENT_EVIDENCE, AUTH_EXECUTABLE_PRESENT

    sides = {a.proposed_side for a in evidenced}
    if not sides <= _VALID_SIDES:
        return NO_TRADE, REASON_UNRECOGNISED_SIDE, AUTH_EXECUTABLE_PRESENT
    if sides == _VALID_SIDES:
        return WAIT, REASON_BUY_SELL_CONFLICT, AUTH_EXECUTABLE_PRESENT
    if sides == {BUY}:
        return BUY, REASON_SINGLE_SIDE, AUTH_EXECUTABLE_PRESENT
    return SELL, REASON_SINGLE_SIDE, AUTH_EXECUTABLE_PRESENT
