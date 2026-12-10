"""contract.py - NEXUS Phase 5D: Offline Shadow Decision Event, schema v1.

A DecisionEvent is a pure, deterministic function of its own input fixture
plus the (read-only) strategy registry and the generator source code it was
built from. No wall clock, no network, no MT5/broker state, no
order-sending capability, no command queue.

Epistemic rule (hard requirement from the Phase 5D brief): a missing piece
of information must stay UNKNOWN. This module enforces a stricter version of
that rule than "default to empty": a key that is *absent* from the input
fixture becomes the literal sentinel ``"UNKNOWN"``, while a key that is
*present* with an empty list means the caller checked and confirmed there is
nothing there. Those are not the same claim and must not collapse into one
value (see memory: "Missing field != verified absence").
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

UNKNOWN = "UNKNOWN"
SCHEMA_VERSION = 1

EVENT_KIND_SHADOW = "SHADOW_HYPOTHETICAL"

BUY, SELL, WAIT, NO_TRADE = "BUY", "SELL", "WAIT", "NO_TRADE"
VALID_DECISIONS = frozenset({BUY, SELL, WAIT, NO_TRADE})

DATA_VALID, DATA_INVALID = "VALID", "INVALID"

# Keys this module is willing to read from a raw input fixture. Anything else
# present in the fixture (e.g. a poisoned "future_outcome" key) is ignored on
# purpose: the contract never conditions a decision on information that could
# only be known after the causal timestamp.
_DESCRIPTIVE_KEYS = (
    "causal_timestamp", "symbol", "timeframe", "market_state",
    "observed_conditions", "alternative_scenarios", "invalidations",
    "available_evidence", "calibration_status",
)

_MISSING = object()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_hash(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def generator_fingerprint() -> dict[str, str]:
    """Hash of the decision-relevant generator code (this package's logic
    files only, not the test suite, not fixtures)."""
    here = Path(__file__).resolve().parent
    files = sorted(["contract.py", "arbiter.py", "registry_lookup.py"])
    hashes = {name: file_sha256(here / name) for name in files}
    combined = canonical_hash(hashes)
    return {"files": hashes, "combined_sha256": combined,
            "package_path": "server/research_scripts/phase5d_shadow_engine_v1"}


def _field_or_unknown(fixture: dict[str, Any], key: str) -> Any:
    value = fixture.get(key, _MISSING)
    return UNKNOWN if value is _MISSING else value


@dataclass(frozen=True)
class CandidateAction:
    """One strategy's proposed action for this event. Authorization is
    reused verbatim from contracts/strategy-registry.json (see
    registry_lookup.classify) - this module does not decide, on its own,
    which strategies are allowed to trade."""

    strategy_id: str
    proposed_side: str
    authorization_status: str
    authorization_source: str
    invalidated: bool = False
    invalidation_reason: str | None = None
    available_evidence: Any = field(default_factory=list)  # list[str] or UNKNOWN
    calibration_status: Any = UNKNOWN

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DecisionEvent:
    schema_version: int
    event_id: str
    event_kind: str
    generator: dict[str, Any]
    causal_timestamp: Any
    symbol: Any
    timeframe: Any
    market_state: Any
    observed_conditions: Any
    alternative_scenarios: Any
    invalidations: Any
    available_evidence: Any
    calibration_status: Any
    candidate_actions: tuple[CandidateAction, ...]
    candidate_actions_known: bool
    data_quality: str
    hypothetical_decision: str
    decision_reason: str
    authorization_status: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


def _candidate_action_from_raw(raw: dict[str, Any], registry_status: dict[str, str]) -> CandidateAction:
    from . import registry_lookup  # local import: keeps the I/O boundary explicit

    strategy_id = raw.get("strategy_id")
    if not isinstance(strategy_id, str) or not strategy_id:
        strategy_id = UNKNOWN
        auth_status, auth_source = registry_lookup.ORPHAN_STRATEGY, "strategy_id missing or invalid"
    else:
        auth_status, auth_source = registry_lookup.classify(strategy_id, registry_status)

    proposed_side = raw.get("proposed_side", UNKNOWN)
    evidence = raw.get("available_evidence", _MISSING)
    evidence = UNKNOWN if evidence is _MISSING else evidence
    return CandidateAction(
        strategy_id=strategy_id,
        proposed_side=proposed_side,
        authorization_status=auth_status,
        authorization_source=auth_source,
        invalidated=bool(raw.get("invalidated", False)),
        invalidation_reason=raw.get("invalidation_reason"),
        available_evidence=evidence,
        calibration_status=raw.get("calibration_status", UNKNOWN),
    )


def build_event(fixture: dict[str, Any], registry_status: dict[str, str]) -> DecisionEvent:
    """Pure function: fixture + registry snapshot -> DecisionEvent.

    Only the keys in ``_DESCRIPTIVE_KEYS`` plus ``candidate_actions`` and
    ``data_quality`` are ever read from ``fixture``. Any other key (future
    outcomes, actual fills, PnL, anything observed after the causal
    timestamp) is silently ignored - not stripped defensively, but simply
    never part of the read path, so it cannot influence the arbitration.
    """
    from . import arbiter

    descriptive = {key: _field_or_unknown(fixture, key) for key in _DESCRIPTIVE_KEYS}

    raw_candidates = fixture.get("candidate_actions", _MISSING)
    candidate_actions_known = raw_candidates is not _MISSING
    if not candidate_actions_known:
        raw_candidates = []
    candidate_actions = tuple(
        _candidate_action_from_raw(raw, registry_status)
        for raw in raw_candidates
        if isinstance(raw, dict)
    )

    data_quality = fixture.get("data_quality", DATA_VALID)
    if data_quality not in (DATA_VALID, DATA_INVALID):
        data_quality = DATA_INVALID  # unrecognised data-quality marker: fail closed

    decision, reason, overall_auth = arbiter.arbitrate(
        candidate_actions, data_quality, candidate_actions_known)

    generator = generator_fingerprint()

    identity_payload = {
        "schema_version": SCHEMA_VERSION,
        "generator_combined_sha256": generator["combined_sha256"],
        "causal_timestamp": descriptive["causal_timestamp"],
        "symbol": descriptive["symbol"],
        "timeframe": descriptive["timeframe"],
        "candidate_actions": [
            (c.strategy_id, c.proposed_side, c.authorization_status, c.invalidated)
            for c in candidate_actions
        ],
        "data_quality": data_quality,
    }
    event_id = "EVT-" + canonical_hash(identity_payload)[:24]

    return DecisionEvent(
        schema_version=SCHEMA_VERSION,
        event_id=event_id,
        event_kind=EVENT_KIND_SHADOW,
        generator=generator,
        candidate_actions=candidate_actions,
        candidate_actions_known=candidate_actions_known,
        data_quality=data_quality,
        hypothetical_decision=decision,
        decision_reason=reason,
        authorization_status=overall_auth,
        **descriptive,
    )
