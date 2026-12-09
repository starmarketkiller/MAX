import os
import pytest
"""Contratto fonte e sealing dell'audit MALAYSIAN_SNR."""
import sys
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, "server")
from research_scripts import malaysian_snr_potential_audit as audit
from research_scripts import build_malaysian_snr_report_evidence as evidence


def _bar(i, o=101.0, h=101.2, l=100.8, c=101.0):
    timestamp = datetime(2026, 1, 1) + timedelta(hours=4 * i)
    return {"time": timestamp.strftime("%Y-%m-%d %H:%M"), "open": o,
            "high": h, "low": l, "close": c}


def _ind(n):
    return {"atr": [1.0] * n}


def test_signal_candidates_are_frozen_and_keep_source_conflicts_separate():
    assert tuple(audit.SIGNAL_CANDIDATES) == (
        "current_site_close_extreme",
        "classic_av_first_wick",
        "classic_av_wick_up_to_3",
        "gap_impulse_first_wick",
        "gap_impulse_first_wick_storyline",
        "gap_impulse_engulf_retest",
        "gap_impulse_flip_first_wick",
    )


def test_momentum_origin_close_open_line_signals_only_on_later_wick_retest():
    candles = [_bar(i) for i in range(8)]
    candles[1] = _bar(1, o=100.3, h=100.4, l=99.8, c=100.0)
    candles[2] = _bar(2, o=100.0, h=102.2, l=99.9, c=102.0)
    candles[4] = _bar(4, o=100.25, h=100.9, l=99.98, c=100.8)
    signal = audit.SourceZoneSignal(
        mode="gap_momentum", momentum_atr=1.0, first_touch_only=True)

    assert signal.signal(candles, _ind(len(candles)), 2) == 0
    assert signal.signal(candles, _ind(len(candles)), 4) == 1


def test_body_touch_consumes_fresh_level_and_later_wick_does_not_reopen_it():
    candles = [_bar(i) for i in range(8)]
    candles[1] = _bar(1, o=100.3, h=100.4, l=99.8, c=100.0)
    candles[2] = _bar(2, o=100.0, h=102.2, l=99.9, c=102.0)
    candles[4] = _bar(4, o=99.99, h=100.7, l=99.9, c=100.5)
    candles[5] = _bar(5, o=100.25, h=100.9, l=99.98, c=100.8)
    signal = audit.SourceZoneSignal(
        mode="gap_momentum", momentum_atr=1.0, first_touch_only=True)

    assert signal.signal(candles, _ind(len(candles)), 4) == 0
    assert signal.signal(candles, _ind(len(candles)), 5) == 0


def test_full_body_break_flips_support_then_allows_resistance_retest():
    candles = [_bar(i) for i in range(8)]
    candles[1] = _bar(1, o=100.3, h=100.4, l=99.8, c=100.0)
    candles[2] = _bar(2, o=100.0, h=102.2, l=99.9, c=102.0)
    candles[4] = _bar(4, o=99.8, h=99.9, l=99.4, c=99.5)
    candles[5] = _bar(5, o=99.75, h=100.02, l=99.1, c=99.2)
    signal = audit.SourceZoneSignal(
        mode="gap_momentum", momentum_atr=1.0, first_touch_only=True,
        only_flipped=True)

    assert signal.signal(candles, _ind(len(candles)), 4) == 0
    assert signal.signal(candles, _ind(len(candles)), 5) == -1


def test_failed_train_keeps_both_holdouts_sealed(monkeypatch):
    candles = [_bar(i) for i in range(240)]
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit.bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "ema200": [100.0] * len(c)})
    monkeypatch.setattr(
        audit, "_run", lambda candidate, management, bar_range,
        costs=audit.COSTS: calls.append(bar_range) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0,
            "max_dd_pct": 2.0, "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit, "_site_funnel", lambda *a: {})
    for candidate in audit.SIGNAL_CANDIDATES.values():
        if candidate.stateful is not None:
            monkeypatch.setattr(candidate.stateful, "census", lambda *a: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SOURCE_VARIANT_EDGE_ON_H4_PROXY"
    assert result["selected_signal_on_train_only"] is None
    assert "validation" not in result
    assert "test" not in result
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_CANDIDATES)


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_unvalidated_legacy_strategy_is_disabled():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    inputs = (root / "MQL5/Include/NEXUS_v1/NXS_Inputs.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "MALAYSIAN_SNR") return false;' in profiles
    assert "InpStrat_MalaysianSNR   = false;" in inputs


@pytest.mark.skipif(
    not os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data_cache", "malaysian_snr_potential_audit_v1.json")),
    reason="BLOCKED_DATA_ARTIFACT: l'artefatto data_cache/malaysian_snr_potential_audit_v1.json non e' versionato e si rigenera solo con un run su dati reali (vietato in MASTER-UNIFICATION-01). Test preservato.")
def test_report_sql_snapshot_reproduces_the_frozen_audit(tmp_path, monkeypatch):
    output = tmp_path / "report.sqlite"
    monkeypatch.setattr(evidence, "OUTPUT", output)

    counts = evidence.build()

    assert counts == {
        "variant_metrics": 7, "report_summary": 1,
        "contract_blockers": 8, "data_quality": 8,
        "audit_scope": 1, "limitations": 6,
    }
    with sqlite3.connect(output) as db:
        gap = db.execute(
            "SELECT trades, profit_factor, expectancy_r FROM variant_metrics "
            "WHERE variant = 'GAP impulso: primo wick'").fetchone()
        summary = db.execute(
            "SELECT train_winners, source_variants FROM report_summary").fetchone()
    assert gap == (16, 0.38, -0.561)
    assert summary == (0, 6)


def test_report_artifact_matches_materialized_sql_evidence():
    root = Path(__file__).resolve().parents[2]
    artifact = json.loads((
        root / "docs/testing/malaysian_snr_audit/artifact.json"
    ).read_text(encoding="utf-8"))
    db_path = root / "docs/testing/malaysian_snr_audit/report_evidence.sqlite"
    sources = {item["id"]: item for item in artifact["sources"]}

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        variants = [dict(row) for row in db.execute(
            sources["variants_sql"]["query"]["sql"])]
        summary = [dict(row) for row in db.execute(
            sources["summary_sql"]["query"]["sql"])]

    expected_variants = sorted(
        artifact["snapshot"]["datasets"]["variant_metrics"],
        key=lambda row: row["profit_factor"], reverse=True)
    assert variants == expected_variants
    assert summary == artifact["snapshot"]["datasets"]["summary"]
