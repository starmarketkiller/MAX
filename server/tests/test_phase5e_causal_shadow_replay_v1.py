"""Phase 5E - Causal Shadow Replay & Decision Quality Validation.

Two groups of tests:

(A) Phase 5D audit (brief Section 1) - re-verify the existing prototype
    before building anything on top of it: the 17 existing tests still
    pass, schema/serialization/compatibility hold, generator hashes are
    independently reproducible, and the package has no indirect executive
    dependency beyond the Python standard library.
(B) Phase 5E robustness (brief Section 5) - determinism, future-field
    invariance, duplicate/out-of-order rejection, timestamp/timezone
    strictness, incomplete input, unauthorized strategies, log integrity,
    separation from execution, baseline immutability, and an explicit
    guard against ever touching the sealed H006 holdout.

All data used is local and already on disk (see dataset.py docstring for
full provenance); nothing here reaches MT5, a broker, or any account.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
RESEARCH = SERVER_DIR / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from phase5d_shadow_engine_v1 import contract, registry_lookup, shadow_mode  # noqa: E402
from phase5e_causal_replay_v1 import baseline_signal, dataset, replay as replay_mod  # noqa: E402
from research_read_model import H006_DATASET_ID  # noqa: E402

PHASE5D_DIR = RESEARCH / "phase5d_shadow_engine_v1"
PHASE5E_DIR = RESEARCH / "phase5e_causal_replay_v1"


# ===========================================================================
# (A) Phase 5D audit
# ===========================================================================

def test_a1_all_17_phase5d_tests_still_pass(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_phase5d_shadow_engine_v1.py", "-q",
         f"--basetemp={tmp_path / 'pt5d'}"],
        cwd=str(SERVER_DIR), capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "17 passed" in result.stdout, result.stdout


def test_a2_schema_and_serialization_unchanged(registry_status=None):
    registry_status = registry_lookup.load_registry_status()
    event = contract.build_event(
        {"causal_timestamp": "2026-01-01T00:00:00Z", "symbol": "EURUSD", "timeframe": "M15",
         "data_quality": "VALID", "candidate_actions": []},
        registry_status,
    )
    assert event.schema_version == contract.SCHEMA_VERSION == 1
    payload = json.loads(json.dumps(event.to_dict(), default=str))
    expected_keys = {
        "schema_version", "event_id", "event_kind", "generator", "causal_timestamp",
        "symbol", "timeframe", "market_state", "observed_conditions",
        "alternative_scenarios", "invalidations", "available_evidence",
        "calibration_status", "candidate_actions", "candidate_actions_known",
        "data_quality", "hypothetical_decision", "decision_reason", "authorization_status",
    }
    assert set(payload.keys()) == expected_keys


def test_a3_generator_hash_independently_reproducible():
    """Recompute the hash completely independently of contract.py's own
    generator_fingerprint() - a fresh hashlib pass over the three files."""
    files = sorted(["contract.py", "arbiter.py", "registry_lookup.py"])
    hashes = {name: hashlib.sha256((PHASE5D_DIR / name).read_bytes()).hexdigest() for name in files}
    blob = json.dumps(hashes, sort_keys=True, separators=(",", ":"), default=str)
    combined = hashlib.sha256(blob.encode("utf-8")).hexdigest()

    reported = contract.generator_fingerprint()
    assert reported["files"] == hashes
    assert reported["combined_sha256"] == combined


def test_a4_integrity_hash_is_not_an_authenticity_guarantee():
    """A SHA-256 match proves 'these exact bytes produced this exact
    digest' (tamper/change detection). It proves nothing about who wrote
    the bytes, whether the logic is correct, or whether it was reviewed.
    Demonstrated concretely: a byte-identical copy of contract.py placed
    anywhere, by anyone, reproduces the same hash - hash equality alone
    cannot distinguish the canonical file from an unreviewed copy."""
    original = (PHASE5D_DIR / "contract.py").read_bytes()
    copy_hash = hashlib.sha256(original).hexdigest()
    canonical_hash = hashlib.sha256((PHASE5D_DIR / "contract.py").read_bytes()).hexdigest()
    assert copy_hash == canonical_hash  # hash equality alone...
    # ...says nothing about provenance: it holds for ANY byte-identical copy,
    # reviewed or not. Authenticity (who produced it, under what review)
    # must come from something else entirely (git history, signed commits,
    # independent review) - never from the hash alone.


def test_a5_no_indirect_executive_dependencies():
    allowed_stdlib = {"__future__", "hashlib", "json", "dataclasses", "pathlib", "typing"}
    allowed_intrapackage = {"contract", "arbiter", "registry_lookup", "shadow_mode"}
    for name in ("__init__.py", "contract.py", "arbiter.py", "registry_lookup.py", "shadow_mode.py"):
        text = (PHASE5D_DIR / name).read_text(encoding="utf-8")
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0].strip()  # drop trailing comments first
            if not (line.startswith("import ") or line.startswith("from ")):
                continue
            if line.startswith("from . import "):
                imported = line[len("from . import "):].strip()
                assert imported in allowed_intrapackage, f"{name}: unexpected intra-package import {raw_line!r}"
                continue
            if line.startswith("from ."):
                module = line[len("from ."):].split(" import", 1)[0].strip()
                assert module in allowed_intrapackage, f"{name}: unexpected intra-package import {raw_line!r}"
                continue
            head = line.replace("from ", "").replace("import ", "")
            module = head.split()[0].split(".")[0]
            assert module in allowed_stdlib, f"{name}: unexpected external import {raw_line!r}"


def test_a6_no_phase3_or_phase4c_decision_contract_doc_found():
    """Regression guard for the negative finding already recorded in
    docs/PHASE5D_OFFLINE_SHADOW_ENGINE.md Sec.2: no artifact named as a
    Phase 3 / Phase 4C *decision contract* was found in this worktree. If
    one appears later this test should be revisited, not silently ignored."""
    repo_root = SERVER_DIR.parent
    hits = list(repo_root.glob("**/*decision_contract*")) + \
        list(repo_root.glob("**/*DECISION_CONTRACT*"))
    hits = [h for h in hits if ".git" not in h.parts]
    assert hits == [], f"unexpected decision-contract artifact(s) found: {hits}"


# ===========================================================================
# (B) Causal replay robustness
# ===========================================================================

@pytest.fixture(scope="module")
def registry_status():
    return registry_lookup.load_registry_status()


@pytest.fixture(scope="module")
def all_rows():
    return dataset.load_bars()


def _toy_rows(n=40, start_epoch=1_600_000_000):
    rows = []
    close = 1800.0
    for i in range(n):
        close += (1 if i % 7 else -3)
        rows.append({
            "bar_epoch": start_epoch + i * dataset.BAR_SECONDS,
            "bar_open_utc": f"2020-01-01T{(i * 4) % 24:02d}:00:00+00:00"
            if i < 6 else None,  # overwritten below with real ISO dates
            "open": close, "high": close + 1, "low": close - 1, "close": close,
            "atr": 1.0, "session": "NY", "hour_utc": float(i % 24), "day_of_week": float(i % 7),
        })
    # build clean, strictly increasing ISO timestamps (avoids the toy loop above)
    import datetime
    base = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
    for i, row in enumerate(rows):
        row["bar_open_utc"] = (base + datetime.timedelta(seconds=i * dataset.BAR_SECONDS)).isoformat()
    return rows


# --- 1. Determinism -----------------------------------------------------

def test_b1_replay_is_deterministic(registry_status):
    rows = _toy_rows(40)
    r1 = replay_mod.replay(rows, registry_status)
    r2 = replay_mod.replay(rows, registry_status)
    assert [r["decision_event"].to_dict() for r in r1] == [r["decision_event"].to_dict() for r in r2]


def test_b1b_real_dataset_slice_is_deterministic(registry_status, all_rows):
    slice_rows = all_rows[:300]
    r1 = replay_mod.replay(slice_rows, registry_status)
    r2 = replay_mod.replay(slice_rows, registry_status)
    assert [e["decision_event"].event_id for e in r1] == [e["decision_event"].event_id for e in r2]


# --- 2. Future-field invariance ------------------------------------------

def test_b2_future_fields_in_row_do_not_change_the_fixture():
    rows = _toy_rows(25)
    signals = baseline_signal.classify_sequence(rows)
    raw_signal, evidence = signals[24]
    clean_fixture, clean_status = replay_mod.build_fixture(rows[24], raw_signal, evidence)

    poisoned_row = dict(rows[24])
    poisoned_row["future_close_next_bar"] = 999999.0
    poisoned_row["actual_outcome"] = "WIN"
    poisoned_fixture, poisoned_status = replay_mod.build_fixture(poisoned_row, raw_signal, evidence)

    assert clean_fixture == poisoned_fixture
    assert clean_status == poisoned_status


# --- 3. Duplicate events --------------------------------------------------

def test_b3_duplicate_bar_epoch_is_rejected(registry_status):
    rows = _toy_rows(10)
    rows_with_dupe = rows[:5] + [rows[4]] + rows[5:]
    with pytest.raises(replay_mod.ReplayOrderError):
        replay_mod.replay(rows_with_dupe, registry_status)


# --- 4. Out-of-order bars --------------------------------------------------

def test_b4_out_of_order_bars_are_rejected(registry_status):
    rows = _toy_rows(30)
    shuffled = rows[:]
    rnd = random.Random(42)
    rnd.shuffle(shuffled)
    assert shuffled != rows  # sanity: the shuffle actually changed the order
    with pytest.raises(replay_mod.ReplayOrderError):
        replay_mod.replay(shuffled, registry_status)


# --- 5. Timestamp and timezone strictness ---------------------------------

def test_b5_naive_timestamp_without_timezone_is_rejected():
    rows = _toy_rows(25)
    naive_row = dict(rows[24])
    naive_row["bar_open_utc"] = "2020-01-02T00:00:00"  # no offset
    with pytest.raises(ValueError):
        replay_mod.build_fixture(naive_row, "NONE", [])


# --- 6. Incomplete input ---------------------------------------------------

def test_b6_missing_close_marks_event_invalid():
    rows = _toy_rows(25)
    incomplete_row = dict(rows[24])
    incomplete_row["close"] = None
    fixture, causal_status = replay_mod.build_fixture(incomplete_row, "INSUFFICIENT_HISTORY", [])
    assert fixture["data_quality"] == "INVALID"


# --- 7. Unauthorized strategies -------------------------------------------

def test_b7_synthetic_signal_strategy_is_not_in_the_real_registry(registry_status):
    assert baseline_signal.SIGNAL_STRATEGY_ID not in registry_status


def test_b7b_every_fired_signal_resolves_to_orphan_on_real_data(registry_status, all_rows):
    records = replay_mod.replay(all_rows, registry_status)
    fired = [r for r in records if r["baseline_raw_signal"] in ("BUY", "SELL", "BOTH")]
    assert len(fired) > 0
    for record in fired:
        event = record["decision_event"]
        assert event.decision_reason == "ORPHAN_STRATEGIES_ONLY"
        assert event.hypothetical_decision == contract.NO_TRADE
        for action in event.candidate_actions:
            assert action.authorization_status == registry_lookup.ORPHAN_STRATEGY


# --- 8. Log integrity at scale ---------------------------------------------

def test_b8_log_integrity_holds_and_detects_tampering_at_scale(tmp_path, registry_status, all_rows):
    records = replay_mod.replay(all_rows[:1000], registry_status)
    log_path = tmp_path / "replay_1000.jsonl"
    replay_mod.persist(records, log_path)
    assert shadow_mode.verify_chain(log_path) is True

    lines = log_path.read_text(encoding="utf-8").splitlines()
    mid = len(lines) // 2
    record = json.loads(lines[mid])
    record["payload"]["hypothetical_decision"] = "TAMPERED"
    lines[mid] = json.dumps(record)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert shadow_mode.verify_chain(log_path) is False


# --- 9. Separation from execution ------------------------------------------

def test_b9_no_execution_capability_in_replay_source_text():
    forbidden_tokens = (
        "OrderSend", "order_send", "socket", "requests", "httpx", "urllib",
        "smtplib", "ftplib", "sqlite3", "durable_queue", "command_queue",
        "MetaTrader", "mt5.", "import mt5", "paramiko",
    )
    package_files = ("__init__.py", "dataset.py", "baseline_signal.py", "replay.py",
                     "research_intelligence_check.py")
    for name in package_files:
        text = (PHASE5E_DIR / name).read_text(encoding="utf-8")
        for token in forbidden_tokens:
            assert token not in text, f"{name} contains forbidden capability token {token!r}"
    # 'subprocess' only appears in this test file (to re-run pytest), never
    # inside the replay package itself - checked explicitly above by omission.
    for name in package_files:
        if name == "__init__.py":
            continue
        text = (PHASE5E_DIR / name).read_text(encoding="utf-8")
        assert "subprocess" not in text


# --- 10. Baseline immutability ----------------------------------------------

def test_b10_source_dataset_hashes_are_pinned_and_match():
    actual = dataset.verify_file_hashes()
    assert actual == dataset.PINNED_SHA256


def test_b10b_rule_parameters_are_pinned():
    assert baseline_signal.WINDOW_N == 20
    assert baseline_signal.SIGNAL_STRATEGY_ID == "REPLAY_SYNTHETIC_RANGE_BREAKOUT_V1"
    assert dataset.LAST_SAFE_BAR_EPOCH_EXCLUSIVE == 1643918400


# --- Explicit sealed-holdout guard ------------------------------------------

def test_b11_never_touches_the_sealed_h006_holdout():
    assert H006_DATASET_ID == "DATASET-P6-H006-HOLDOUT-20220204-20230203"

    # the last bar this replay ever uses closes strictly before the holdout start.
    # (phase6/H006 may be *mentioned* in explanatory docstrings/comments - that is
    # transparency, not a dependency. What must never happen is actually reading a
    # phase6 path, checked below via a path-literal scan, not a bare word-ban.)
    import datetime
    last_bar_open = datetime.datetime.fromtimestamp(
        dataset.LAST_SAFE_BAR_EPOCH_EXCLUSIVE, tz=datetime.timezone.utc
    )
    holdout_start = datetime.datetime(2022, 2, 4, tzinfo=datetime.timezone.utc)
    assert last_bar_open + datetime.timedelta(hours=4) <= holdout_start

    forbidden_path_literals = ("research_scripts/phase6", "research_scripts\\phase6",
                               "phase6/", "phase6\\", "H006_frozen_spec", "true_holdout_declaration")
    for name in ("__init__.py", "dataset.py", "baseline_signal.py", "replay.py",
                 "research_intelligence_check.py"):
        text = (PHASE5E_DIR / name).read_text(encoding="utf-8")
        for literal in forbidden_path_literals:
            assert literal not in text, f"{name} references a phase6/holdout path literal {literal!r}"

    assert "phase6" not in str(dataset.DATASET_ROOT).lower()
    assert "market_state_v1" in str(dataset.DATASET_ROOT).lower()


def test_b11b_real_dataset_coverage_stays_inside_phase5_5_range(all_rows):
    epochs = [r["bar_epoch"] for r in all_rows]
    assert max(epochs) < dataset.LAST_SAFE_BAR_EPOCH_EXCLUSIVE


# --- Baseline vs Shadow matrix consistency (brief Section 4) --------------

def test_matrix_every_baseline_category_maps_to_the_expected_shadow_reason(registry_status, all_rows):
    records = replay_mod.replay(all_rows, registry_status)
    from collections import Counter
    by_raw = Counter(r["baseline_raw_signal"] for r in records)
    by_reason = Counter(r["decision_event"].decision_reason for r in records)

    fired = by_raw.get("BUY", 0) + by_raw.get("SELL", 0) + by_raw.get("BOTH", 0)
    assert fired == by_reason.get("ORPHAN_STRATEGIES_ONLY", 0)
    assert by_raw.get("NONE", 0) == by_reason.get("NO_CANDIDATE_ACTIONS_CONFIRMED_EMPTY", 0)
    assert by_raw.get("INSUFFICIENT_HISTORY", 0) == by_reason.get("INVALID_DATA", 0)
    assert sum(by_raw.values()) == len(all_rows) == sum(by_reason.values())


# ===========================================================================
# (C) Phase 5E extension, 2026-10-20: resistance/liquidity wording +
#     Research Intelligence reuse (user-requested continuation of Phase 5E)
# ===========================================================================

def test_c1_resistance_support_wording_used_for_fired_signals(registry_status):
    rising = _toy_rows(40, start_epoch=1_600_000_000)  # net upward drift -> exercises BUY + NONE
    falling = []
    for row in rising:
        mirrored = dict(row)
        mirrored["close"] = 3600.0 - row["close"]  # mirror around a constant -> net downward drift
        mirrored["high"], mirrored["low"] = mirrored["close"] + 1, mirrored["close"] - 1
        falling.append(mirrored)

    saw_buy = saw_sell = saw_none = False
    for rows in (rising, falling):
        for row, (raw_signal, evidence) in zip(rows, baseline_signal.classify_sequence(rows)):
            fixture, _ = replay_mod.build_fixture(row, raw_signal, evidence)
            if raw_signal == "BUY":
                saw_buy = True
                assert any("resistance_range_high" in c for c in fixture["observed_conditions"])
                assert any("resistance_break" in s for s in fixture["alternative_scenarios"])
            elif raw_signal == "SELL":
                saw_sell = True
                assert any("support_range_low" in c for c in fixture["observed_conditions"])
                assert any("support_break" in s for s in fixture["alternative_scenarios"])
            elif raw_signal == "NONE":
                saw_none = True
                assert any("inside_the_established_support_resistance_range" in c
                           for c in fixture["observed_conditions"])
    assert saw_buy and saw_sell and saw_none, "toy sequences did not exercise all three labelled cases"


def test_c2_relabelling_does_not_change_the_real_dataset_decision_matrix(registry_status, all_rows):
    """The wording change must be cosmetic only: identical decision/reason/
    authorization counts as the pre-relabelling run documented in
    docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md (620 BUY, 416 SELL, 3752 NONE,
    20 INSUFFICIENT_HISTORY on the 4808-bar real dataset)."""
    from collections import Counter
    records = replay_mod.replay(all_rows, registry_status)
    by_raw = Counter(r["baseline_raw_signal"] for r in records)
    assert by_raw == {"BUY": 620, "SELL": 416, "NONE": 3752, "INSUFFICIENT_HISTORY": 20}
    by_decision = Counter(r["decision_event"].hypothetical_decision for r in records)
    assert by_decision == {"NO_TRADE": 4808}


def test_c3_research_intelligence_authorization_cross_check_is_real_and_reproducible():
    """Reuses research_intelligence_v1.authorization.classify() (unmodified)
    to independently classify this replay's own action. Because the replay
    reads real market data, the catalog's own fail-stricter rule escalates
    every candidate kind to APPROVAL_REQUIRED - recorded as found, not
    adjusted to read AUTO_SAFE."""
    from phase5e_causal_replay_v1 import research_intelligence_check as ric

    for kind in ("SYNTHETIC_DRY_RUN", "REVIEW_EXPERIMENT", "INTEGRITY_CHECK"):
        mode, reasons = ric.classify_replay_action(kind)
        assert mode == "APPROVAL_REQUIRED"
        assert any("real market data" in reason for reason in reasons)

    mode, reasons = ric.classify_replay_action("RUN_EXPERIMENT_REAL_DATA")
    assert mode == "APPROVAL_REQUIRED"
    assert any(f"RUN_EXPERIMENT_REAL_DATA -> {mode}" in reason for reason in reasons)


def test_c4_unknown_action_kind_fails_closed_to_prohibited():
    from phase5e_causal_replay_v1 import research_intelligence_check as ric
    mode, reasons = ric.classify_replay_action("NOT_A_REAL_ACTION_KIND")
    assert mode == "PROHIBITED"
