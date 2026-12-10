"""dataset.py - read-only loader for the canonical MARKET_STATE_V1 dataset.

This is the *same* dataset already materialized at
server/research_datasets/market_state_v1/ (see manifest.json and README.md
there): XAUUSD H4, Dukascopy BID OHLC, 2019-02-03..2022-02-03,
validation_integrity = DISCOVERY_REUSE (explicitly NOT a true holdout). The
true H006 holdout (DATASET-P6-H006-HOLDOUT-20220204-20230203, under the
separate phase6 research directory) is a disjoint, later period and is
never read by this module.

Nothing here regenerates, refits or recomputes a single feature: every
column consumed was already built, trailing/causal by construction, and
leakage-audited in server/research_scripts/phase5_5/ (see
leakage_guard_report_v1.json, overall_verdict LEAKAGE_GUARD_PASS, and
vault/01-Trading/_phase4_artifacts/phase5_market_state_dataset_schema.md:
"ogni .rolling() e' trailing ... nessuna feature usa barre successive a
quella di osservazione").
"""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Any

DATASET_ROOT = Path(__file__).resolve().parents[3] / "server" / "research_datasets" / "market_state_v1"
BARS_PATH = DATASET_ROOT / "xauusd_h4_bars.csv"
STATE_PATH = DATASET_ROOT / "market_state_dataset_v1.csv"

PINNED_SHA256 = {
    "xauusd_h4_bars.csv": "4f4a248ddfab4f0dafcab5274633e3001c9b6adcb922b71c733069668cf7ebcb",
    "market_state_dataset_v1.csv": "886c48342a0b29e6cd4aef7154e1b0cf9ba18acd8826e14eaad206dc1bb1df17",
}

DATASET_ID = "MARKET_STATE_V1_436265d450475aaa"
SYMBOL = "XAUUSD"
TIMEFRAME = "H4"
BAR_SECONDS = 4 * 3600

# The dataset's documented coverage ends at bar-open 2022-02-03T20:00:00Z,
# whose close is exactly 2022-02-04T00:00:00Z - the first instant of the
# sealed H006 holdout window (DATASET-P6-H006-HOLDOUT-20220204-20230203).
# To keep a clean, unambiguous safety margin this replay drops that final
# bar rather than argue about a boundary instant.
LAST_SAFE_BAR_EPOCH_EXCLUSIVE = 1643918400  # 2022-02-03T20:00:00Z, excluded

_FEATURE_COLUMNS = (
    "atr", "return_direction", "dist_from_rolling_high_atr",
    "dist_from_rolling_low_atr", "position_in_rolling_range",
    "hour_utc", "session", "day_of_week",
)


class IntegrityError(RuntimeError):
    pass


def verify_file_hashes() -> dict[str, str]:
    """Fail-closed: recompute both files' SHA-256 and compare to the pinned
    values. Raises IntegrityError on any mismatch rather than silently
    proceeding on a changed or substituted dataset."""
    actual = {}
    for name, path in (("xauusd_h4_bars.csv", BARS_PATH), ("market_state_dataset_v1.csv", STATE_PATH)):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        actual[name] = digest
        if digest != PINNED_SHA256[name]:
            raise IntegrityError(
                f"{name}: sha256 {digest} does not match pinned {PINNED_SHA256[name]} - "
                "refusing to replay over a changed or substituted dataset"
            )
    return actual


def _float_or_none(value: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def load_bars() -> list[dict[str, Any]]:
    """Join the two real CSVs on bar_epoch, sorted by bar_epoch ascending,
    excluding the final boundary bar (see LAST_SAFE_BAR_EPOCH_EXCLUSIVE).
    Raises IntegrityError if the files were altered since they were pinned.
    """
    verify_file_hashes()

    with BARS_PATH.open("r", newline="", encoding="utf-8") as fh:
        bars = {int(row["bar_epoch"]): row for row in csv.DictReader(fh)}
    with STATE_PATH.open("r", newline="", encoding="utf-8") as fh:
        states = {int(row["bar_epoch"]): row for row in csv.DictReader(fh)}

    if bars.keys() != states.keys():
        raise IntegrityError("bar_epoch key sets differ between the two source CSVs")

    joined: list[dict[str, Any]] = []
    for epoch in sorted(bars):
        if epoch >= LAST_SAFE_BAR_EPOCH_EXCLUSIVE:
            continue
        bar = bars[epoch]
        state = states[epoch]
        row = {
            "bar_epoch": epoch,
            "bar_open_utc": bar["bar_time_utc"],
            "open": _float_or_none(bar["open"]),
            "high": _float_or_none(bar["high"]),
            "low": _float_or_none(bar["low"]),
            "close": _float_or_none(bar["close"]),
        }
        for col in _FEATURE_COLUMNS:
            raw = state.get(col)
            row[col] = _float_or_none(raw) if col not in ("session",) else (raw or None)
        joined.append(row)

    # strict monotonic ordering is a precondition the replay relies on;
    # verify it once here rather than trusting the CSV's own row order.
    epochs = [r["bar_epoch"] for r in joined]
    if epochs != sorted(epochs) or len(set(epochs)) != len(epochs):
        raise IntegrityError("joined dataset is not strictly increasing / contains duplicate bar_epoch")

    return joined
