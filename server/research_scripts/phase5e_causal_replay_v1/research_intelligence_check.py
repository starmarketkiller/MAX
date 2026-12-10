"""research_intelligence_check.py - Phase 5E extension (2026-10-20).

Reuses, rather than reimplements, the existing fail-closed action
classifier in research_intelligence_v1.authorization to independently
cross-check whether this replay would be auto-executable by the autonomous
research loop, or would require human approval under that same catalog.

This does not gate anything in this package: Phase 5D's contract/arbiter
are frozen and unmodified (see docs/PHASE5D_OFFLINE_SHADOW_ENGINE.md). It is
an additional, honest check reusing an existing contract, reported as
evidence in docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md - the result is recorded
as found, not adjusted to produce a particular answer.
"""
from __future__ import annotations

from typing import Any


def classify_replay_action(kind: str = "SYNTHETIC_DRY_RUN") -> tuple[str, list[str]]:
    """Classify this replay's own action via the real, unmodified
    research_intelligence_v1.authorization.classify(). ``real_data=True``
    because the replay reads real XAUUSD H4 bars (DISCOVERY_REUSE, not the
    sealed H006 holdout) - that is a fact about the input, not a parameter
    tuned to reach a preferred verdict."""
    from research_intelligence_v1 import authorization

    params: dict[str, Any] = {
        "description": "Phase 5E causal shadow replay over the local MARKET_STATE_V1 "
                       "XAUUSD H4 dataset (DISCOVERY_REUSE, not a sealed holdout)",
        "dataset": {"split": "discovery_reuse"},
        "real_data": True,
        "paths": ["server/research_scripts/phase5e_causal_replay_v1/"],
        "estimated_seconds": 10,
    }
    return authorization.classify(kind, params)
