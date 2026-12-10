"""registry_lookup.py - read-only reuse of contracts/strategy-registry.json
for per-strategy authorization status.

No parallel reimplementation: the meaning of each ``status`` value (ACTIVE,
EXPERIMENTAL, SHADOW_ONLY, RESEARCH_ONLY, DEPRECATED, DISABLED) is defined by
contracts/strategy-registry.schema.json, not re-derived here. This module
only maps that canonical status onto the three authorization buckets the
Phase 5D arbiter needs, and never writes to the registry.
"""
from __future__ import annotations

import json
from pathlib import Path

AUTHORIZED_EXECUTABLE = "AUTHORIZED_EXECUTABLE"
OBSERVATION_ONLY = "OBSERVATION_ONLY"
ORPHAN_STRATEGY = "ORPHAN_STRATEGY"

# Only a strategy the canonical registry itself marks ACTIVE may ever reach
# the executable side of the arbiter. Every other known status (EXPERIMENTAL,
# SHADOW_ONLY, RESEARCH_ONLY, DEPRECATED, DISABLED) is observation-only here:
# it can be recorded and reasoned about in the shadow log, but can never flip
# the hypothetical decision to BUY/SELL.
EXECUTABLE_REGISTRY_STATUSES = frozenset({"ACTIVE"})


def default_registry_path() -> Path:
    # server/research_scripts/phase5d_shadow_engine_v1/registry_lookup.py
    #   -> parents[0]=phase5d_shadow_engine_v1 [1]=research_scripts [2]=server [3]=repo root
    return Path(__file__).resolve().parents[3] / "contracts" / "strategy-registry.json"


def load_registry_status(path: Path | None = None) -> dict[str, str]:
    """Read-only load of {strategy_id: status} from the canonical registry."""
    path = path or default_registry_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for strategy in data.get("strategies", []):
        if not isinstance(strategy, dict):
            continue
        strategy_id = strategy.get("strategy_id")
        status = strategy.get("status")
        if isinstance(strategy_id, str) and isinstance(status, str):
            out[strategy_id] = status
    return out


def classify(strategy_id: str, registry_status: dict[str, str]) -> tuple[str, str]:
    """Return (authorization_status, authorization_source) for one strategy_id.

    Fail-closed: a strategy_id absent from the registry is ORPHAN_STRATEGY,
    never silently treated as authorized.
    """
    status = registry_status.get(strategy_id)
    if status is None:
        return ORPHAN_STRATEGY, "contracts/strategy-registry.json#NOT_FOUND"
    if status in EXECUTABLE_REGISTRY_STATUSES:
        return AUTHORIZED_EXECUTABLE, f"contracts/strategy-registry.json#{status}"
    return OBSERVATION_ONLY, f"contracts/strategy-registry.json#{status}"
