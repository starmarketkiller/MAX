"""shadow_mode.py - observational-only path.

Historical or local-fixture input in, a hypothetical DecisionEvent plus a
chained, append-only log line out. This module has no execution capability
by construction:

- it never imports a network, broker, MT5, bridge, queue or child-process
  module (verified both by this file's own import list and by a static
  source-text test in test_phase5d_shadow_engine_v1.py, the same
  "parse-don't-execute" technique used for the Phase 5B/5C MQL5 harnesses);
- the only filesystem write is ``open(path, "a", ...)`` - append mode only,
  never "w" or "r+", so a previous line can never be rewritten by this code;
- it never reads the trade_events ledger, any sqlite database, or any
  "future" field of its own input (see contract.build_event), so a decision
  can never be conditioned on an outcome that happened after it.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contract import DecisionEvent, build_event, canonical_hash

GENESIS_HASH = "0" * 64


def process_fixtures(fixtures: list[dict[str, Any]],
                      registry_status: dict[str, str]) -> list[DecisionEvent]:
    """Pure: build one DecisionEvent per fixture. No I/O beyond what the
    caller already did to produce ``registry_status`` (see
    registry_lookup.load_registry_status)."""
    return [build_event(fixture, registry_status) for fixture in fixtures]


def _last_record_hash(log_path: Path) -> str:
    if not log_path.is_file() or log_path.stat().st_size == 0:
        return GENESIS_HASH
    last_line = None
    with log_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                last_line = line
    if last_line is None:
        return GENESIS_HASH
    return json.loads(last_line)["record_hash"]


def append_chain(events: list[DecisionEvent], log_path: Path) -> list[dict[str, Any]]:
    """Append ``events`` to a hash-chained JSONL log and return the written
    records. Each record links to the previous one's hash; the file handle
    is opened in append-only mode so an existing line can never be altered
    by this function."""
    prev_hash = _last_record_hash(log_path)
    written: list[dict[str, Any]] = []
    with log_path.open("a", encoding="utf-8") as fh:
        for event in events:
            record = {"prev_hash": prev_hash, "payload": event.to_dict()}
            record["record_hash"] = canonical_hash(record)
            fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")
            written.append(record)
            prev_hash = record["record_hash"]
    return written


def verify_chain(log_path: Path) -> bool:
    """Recompute every hash in the log and check the chain is intact. Any
    edited, reordered, inserted or deleted line breaks this."""
    prev_hash = GENESIS_HASH
    if not log_path.is_file():
        return True
    with log_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("prev_hash") != prev_hash:
                return False
            claimed = record.get("record_hash")
            check = {"prev_hash": record.get("prev_hash"), "payload": record.get("payload")}
            if canonical_hash(check) != claimed:
                return False
            prev_hash = claimed
    return True
