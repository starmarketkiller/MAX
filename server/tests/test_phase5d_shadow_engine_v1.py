"""Phase 5D - Offline Shadow Decision Engine: deterministic, offline tests.

No MT5, no network, no broker, no live/demo account. Every test here either
(a) calls the real contract/arbiter/registry_lookup/shadow_mode code on
synthetic, hand-written fixtures, or (b) statically scans this package's own
source text for forbidden capability tokens - the same "parse, don't
execute" technique already used for the Phase 5B/5C MQL5 harness audits.

The ten numbered groups below correspond 1:1 to the ten mandatory test
categories in the Phase 5D brief (Section 5).
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from phase5d_shadow_engine_v1 import arbiter, contract, registry_lookup, shadow_mode  # noqa: E402

PACKAGE_DIR = RESEARCH / "phase5d_shadow_engine_v1"
BASELINE_FIXTURE_PATH = PACKAGE_DIR / "fixtures" / "baseline_events_v1.json"
BASELINE_FIXTURE_SHA256 = "7646a8d06b842c7ed902e3682aba5b2289ef5d039a348c693e1c42fa50810074"


@pytest.fixture(scope="module")
def registry_status() -> dict[str, str]:
    return registry_lookup.load_registry_status()


@pytest.fixture(scope="module")
def baseline_cases() -> dict[str, dict]:
    doc = json.loads(BASELINE_FIXTURE_PATH.read_text(encoding="utf-8"))
    return {f["_meta"]["case"]: f for f in doc["fixtures"]}


def _without_meta(fixture: dict) -> dict:
    out = copy.deepcopy(fixture)
    out.pop("_meta", None)
    return out


# ---------------------------------------------------------------------------
# 1. Schema and serialization
# ---------------------------------------------------------------------------

def test_1_schema_and_serialization(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["single_side_buy_executable_evidenced"])
    event = contract.build_event(fixture, registry_status)

    assert event.schema_version == contract.SCHEMA_VERSION == 1
    payload = event.to_dict()

    # round-trips through JSON with no loss of the fields the brief requires
    reloaded = json.loads(json.dumps(payload, default=str))
    required_keys = {
        "schema_version", "event_id", "event_kind", "generator", "causal_timestamp",
        "symbol", "timeframe", "market_state", "observed_conditions",
        "alternative_scenarios", "invalidations", "available_evidence",
        "calibration_status", "candidate_actions", "candidate_actions_known",
        "data_quality", "hypothetical_decision", "decision_reason",
        "authorization_status",
    }
    assert required_keys <= reloaded.keys()
    assert reloaded["hypothetical_decision"] == contract.BUY
    assert reloaded["event_kind"] == "SHADOW_HYPOTHETICAL"


# ---------------------------------------------------------------------------
# 2. Determinism
# ---------------------------------------------------------------------------

def test_2_determinism_same_input_same_output(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["buy_sell_conflict_forces_wait"])
    event_a = contract.build_event(fixture, registry_status)
    event_b = contract.build_event(copy.deepcopy(fixture), registry_status)
    assert event_a.to_dict() == event_b.to_dict()
    assert event_a.event_id == event_b.event_id


# ---------------------------------------------------------------------------
# 3. Causality
# ---------------------------------------------------------------------------

def test_3a_causal_timestamp_comes_from_input_not_wall_clock(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["single_side_sell_executable_evidenced"])
    event = contract.build_event(fixture, registry_status)
    assert event.causal_timestamp == fixture["causal_timestamp"] == "2026-01-05T14:00:00Z"


def test_3b_no_wall_clock_source_in_decision_code():
    forbidden = ("datetime.now(", "datetime.utcnow(", "time.time(", "time.localtime(")
    for name in ("contract.py", "arbiter.py", "registry_lookup.py", "shadow_mode.py"):
        text = (PACKAGE_DIR / name).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"{name} contains wall-clock source {token!r}"


def test_3c_future_outcome_fields_are_never_read(registry_status, baseline_cases):
    clean = _without_meta(baseline_cases["single_side_buy_executable_evidenced"])
    poisoned = copy.deepcopy(clean)
    poisoned["future_outcome"] = "WIN"
    poisoned["actual_pnl"] = 999.0
    poisoned["result_known_after_close"] = True

    event_clean = contract.build_event(clean, registry_status)
    event_poisoned = contract.build_event(poisoned, registry_status)
    assert event_clean.to_dict() == event_poisoned.to_dict()


# ---------------------------------------------------------------------------
# 4. Missing data
# ---------------------------------------------------------------------------

def test_4a_absent_key_becomes_unknown_sentinel(registry_status):
    minimal = {"causal_timestamp": "2026-02-01T00:00:00Z", "symbol": "EURUSD",
               "timeframe": "M15", "data_quality": "VALID"}
    event = contract.build_event(minimal, registry_status)
    assert event.market_state == contract.UNKNOWN
    assert event.observed_conditions == contract.UNKNOWN
    assert event.alternative_scenarios == contract.UNKNOWN
    assert event.invalidations == contract.UNKNOWN
    assert event.available_evidence == contract.UNKNOWN
    assert event.calibration_status == contract.UNKNOWN
    # candidate_actions key itself was absent: distinguished from "confirmed empty"
    assert event.candidate_actions_known is False
    assert event.authorization_status == arbiter.AUTH_NO_CANDIDATES_UNKNOWN


def test_4b_present_empty_list_is_not_the_same_as_unknown(registry_status):
    confirmed_empty = {"causal_timestamp": "2026-02-01T00:00:00Z", "symbol": "EURUSD",
                        "timeframe": "M15", "observed_conditions": [], "data_quality": "VALID",
                        "candidate_actions": []}
    event = contract.build_event(confirmed_empty, registry_status)
    assert event.observed_conditions == []
    assert event.observed_conditions != contract.UNKNOWN
    assert event.candidate_actions_known is True
    assert event.authorization_status == arbiter.AUTH_NO_CANDIDATES_CONFIRMED_EMPTY
    assert event.decision_reason == arbiter.REASON_NO_CANDIDATES_CONFIRMED_EMPTY


# ---------------------------------------------------------------------------
# 5. BUY/SELL conflict
# ---------------------------------------------------------------------------

def test_5_buy_sell_conflict_forces_wait(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["buy_sell_conflict_forces_wait"])
    event = contract.build_event(fixture, registry_status)
    assert event.hypothetical_decision == contract.WAIT
    assert event.decision_reason == arbiter.REASON_BUY_SELL_CONFLICT


# ---------------------------------------------------------------------------
# 6. Orphan strategies
# ---------------------------------------------------------------------------

def test_6_orphan_strategy_excluded_from_arbitration(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["orphan_strategy_only"])
    event = contract.build_event(fixture, registry_status)
    assert len(event.candidate_actions) == 1
    assert event.candidate_actions[0].authorization_status == registry_lookup.ORPHAN_STRATEGY
    assert event.hypothetical_decision == contract.NO_TRADE
    assert event.decision_reason == arbiter.REASON_ORPHAN_ONLY


def test_6b_research_only_strategy_cannot_flip_the_decision(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["research_only_strategy_cannot_flip_decision"])
    event = contract.build_event(fixture, registry_status)
    assert event.candidate_actions[0].strategy_id == "CISD_TRUE"
    assert event.candidate_actions[0].authorization_status == registry_lookup.OBSERVATION_ONLY
    # recorded for research observability, but excluded from executable arbitration
    assert event.hypothetical_decision == contract.WAIT
    assert event.decision_reason == arbiter.REASON_OBSERVATION_ONLY


# ---------------------------------------------------------------------------
# 7. WAIT and NO_TRADE are recorded (not dropped)
# ---------------------------------------------------------------------------

def test_7_wait_and_no_trade_are_both_written_to_the_shadow_log(tmp_path, registry_status,
                                                                 baseline_cases):
    fixtures = [
        _without_meta(baseline_cases["insufficient_evidence_waits"]),       # -> WAIT
        _without_meta(baseline_cases["invalid_data_blocks_regardless_of_side"]),  # -> NO_TRADE
    ]
    events = shadow_mode.process_fixtures(fixtures, registry_status)
    assert [e.hypothetical_decision for e in events] == [contract.WAIT, contract.NO_TRADE]

    log_path = tmp_path / "shadow_log.jsonl"
    written = shadow_mode.append_chain(events, log_path)
    assert len(written) == 2

    lines = log_path.read_text(encoding="utf-8").splitlines()
    decisions_in_log = [json.loads(line)["payload"]["hypothetical_decision"] for line in lines]
    assert decisions_in_log == [contract.WAIT, contract.NO_TRADE]


# ---------------------------------------------------------------------------
# 8. Provenance and hash
# ---------------------------------------------------------------------------

def test_8a_generator_hash_matches_the_actual_source_on_disk(registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["single_side_buy_executable_evidenced"])
    event = contract.build_event(fixture, registry_status)

    for name, claimed_hash in event.generator["files"].items():
        real_hash = hashlib.sha256((PACKAGE_DIR / name).read_bytes()).hexdigest()
        assert claimed_hash == real_hash, f"{name}: generator hash does not match file on disk"

    recomputed_combined = contract.canonical_hash(event.generator["files"])
    assert recomputed_combined == event.generator["combined_sha256"]


def test_8b_registry_status_is_reused_not_reimplemented():
    """Independently re-parse contracts/strategy-registry.json in this test
    and confirm registry_lookup reports the exact same status - proving it
    reads the canonical file rather than duplicating its data."""
    path = registry_lookup.default_registry_path()
    raw = json.loads(path.read_text(encoding="utf-8"))
    independent = {s["strategy_id"]: s["status"] for s in raw["strategies"]
                   if "strategy_id" in s and "status" in s}
    via_module = registry_lookup.load_registry_status()
    assert independent == via_module
    assert via_module["ADX_RSI"] == "ACTIVE"
    assert via_module["CISD_TRUE"] == "RESEARCH_ONLY"


# ---------------------------------------------------------------------------
# 9. Baseline immutability
# ---------------------------------------------------------------------------

def test_9_baseline_fixture_file_hash_is_pinned():
    actual = hashlib.sha256(BASELINE_FIXTURE_PATH.read_bytes()).hexdigest()
    assert actual == BASELINE_FIXTURE_SHA256, (
        "fixtures/baseline_events_v1.json changed since it was pinned - "
        "if intentional, regenerate the constant and record why in the Phase 5D doc"
    )


def test_9b_shadow_log_chain_detects_tampering(tmp_path, registry_status, baseline_cases):
    fixture = _without_meta(baseline_cases["single_side_buy_executable_evidenced"])
    event = contract.build_event(fixture, registry_status)
    log_path = tmp_path / "chain.jsonl"
    shadow_mode.append_chain([event], log_path)
    assert shadow_mode.verify_chain(log_path) is True

    lines = log_path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["payload"]["hypothetical_decision"] = "BUY_TAMPERED"
    log_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert shadow_mode.verify_chain(log_path) is False


# ---------------------------------------------------------------------------
# 10. No execution capability
# ---------------------------------------------------------------------------

def test_10_no_execution_capability_in_source_text():
    forbidden_tokens = (
        "OrderSend", "order_send", "socket", "subprocess", "requests", "httpx",
        "urllib", "smtplib", "ftplib", "sqlite3", "durable_queue", "command_queue",
        "MetaTrader", "mt5.", "import mt5", "paramiko",
    )
    module_files = ["__init__.py", "contract.py", "arbiter.py", "registry_lookup.py",
                    "shadow_mode.py"]
    for name in module_files:
        text = (PACKAGE_DIR / name).read_text(encoding="utf-8")
        for token in forbidden_tokens:
            assert token not in text, f"{name} contains forbidden capability token {token!r}"


def test_10b_shadow_log_is_append_only_never_truncated(tmp_path, registry_status, baseline_cases):
    fixture_a = _without_meta(baseline_cases["single_side_buy_executable_evidenced"])
    fixture_b = _without_meta(baseline_cases["single_side_sell_executable_evidenced"])
    log_path = tmp_path / "append_only.jsonl"

    event_a = contract.build_event(fixture_a, registry_status)
    shadow_mode.append_chain([event_a], log_path)
    size_after_first = log_path.stat().st_size

    event_b = contract.build_event(fixture_b, registry_status)
    shadow_mode.append_chain([event_b], log_path)

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert log_path.stat().st_size > size_after_first
    # the first line is still exactly what the first write produced
    first_record = json.loads(lines[0])
    assert first_record["payload"]["hypothetical_decision"] == contract.BUY
    assert first_record["prev_hash"] == shadow_mode.GENESIS_HASH
