"""Vincoli della coda completa di audit strategia-per-strategia."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import backtest as bt  # noqa: E402
import strategy_audit_program as sap  # noqa: E402


def test_queue_contains_every_research_strategy_once():
    queued = sap.STRATEGY_AUDIT_ORDER
    assert len(queued) == len(set(queued))
    assert set(queued) - {"ELLIOTT"} == set(bt.STRATEGIES)


def test_queue_starts_with_current_candidates_and_exposes_elliott_blocker():
    artifact = sap.build_program()
    assert sap.STRATEGY_AUDIT_ORDER[:2] == ("MACD", "TSI")
    # 41 strategie schedulate (d8) + varianti di ricerca accodate PENDING dal candidato (MASTER-UNIFICATION-01)
    assert len(artifact["strategies"]) == len(sap.STRATEGY_AUDIT_ORDER) == 41 + len(sap.UNSCHEDULED_RESEARCH_VARIANTS)
    assert all(r["status"] == "PENDING" for r in artifact["strategies"] if r["strategy"] in sap.UNSCHEDULED_RESEARCH_VARIANTS)
    macd = artifact["strategies"][0]
    tsi = artifact["strategies"][1]
    scalp_ema = artifact["strategies"][2]
    scalp_bb_fade = artifact["strategies"][3]
    scalp_rsi_snap = artifact["strategies"][4]
    scalp_range_brk = artifact["strategies"][5]
    ema_pullback = artifact["strategies"][6]
    assert macd["status"] == "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
    assert tsi["status"] == "REJECTED_VALIDATION_EDGE"
    assert scalp_ema["status"] == "REJECTED_TEST_EDGE_ON_H4_PROXY"
    assert scalp_bb_fade["status"] == "REJECTED_VALIDATION_EDGE"
    assert scalp_rsi_snap["status"] == "PAUSED_INSUFFICIENT_TRAIN_SAMPLE"
    assert scalp_range_brk["status"] == "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
    assert ema_pullback["status"] == "PAUSED_INSUFFICIENT_TRAIN_SAMPLE"
    rsi_div = artifact["strategies"][7]
    assert rsi_div["status"] == "REJECTED_VALIDATION_EDGE"
    breakout_acc = artifact["strategies"][8]
    assert breakout_acc["status"] == "PAUSED_INSUFFICIENT_TEST_SAMPLE"
    adx_rsi = artifact["strategies"][9]
    assert adx_rsi["status"] == "REJECTED_TRAIN_EDGE"
    bollinger = artifact["strategies"][10]
    assert bollinger["status"] == "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
    bb_squeeze = artifact["strategies"][11]
    assert bb_squeeze["status"] == "REJECTED_TRAIN_EDGE"
    ichimoku = artifact["strategies"][12]
    assert ichimoku["status"] == "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
    london_bo = artifact["strategies"][13]
    assert london_bo["status"] == "REJECTED_TRAIN_EDGE"
    range_fade = artifact["strategies"][14]
    assert range_fade["status"] == "REJECTED_TRAIN_EDGE"
    sar = artifact["strategies"][15]
    assert sar["status"] == "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
    bjorgum = artifact["strategies"][16]
    assert bjorgum["status"] == "PROVISIONAL_RESEARCH_PASS_BROKER_SPEC_UNVERIFIED"
    order_block = artifact["strategies"][17]
    assert order_block["status"] == "REJECTED_TRAIN_EDGE"
    ob_mit = artifact["strategies"][18]
    assert ob_mit["status"] == "REJECTED_TRAIN_EDGE_NXR_PATH_UNVALIDATED"
    fvg_cont = artifact["strategies"][19]
    assert fvg_cont["status"] == "REJECTED_TEST_EDGE_PRODUCTION_H1_UNVALIDATED"
    fvg_mit = artifact["strategies"][20]
    assert fvg_mit["status"] == "REJECTED_VALIDATION_EDGE_NXR_PATH_UNVALIDATED"
    ifvg = artifact["strategies"][21]
    assert ifvg["status"] == "PAUSED_INSUFFICIENT_TRAIN_SAMPLE_NXR_PATH_UNVALIDATED"
    liq_sweep = artifact["strategies"][22]
    assert liq_sweep["status"] == "REJECTED_TEST_EDGE_LONG_ONLY_POSTHOC_UNVALIDATED"
    turtle_soup = artifact["strategies"][23]
    assert turtle_soup["status"] == "IN_PROGRESS"
    elliott = next(row for row in artifact["strategies"]
                   if row["strategy"] == "ELLIOTT")
    assert elliott["status"] == "BLOCKED_MISSING_RESEARCH_IMPLEMENTATION"


def test_risk_is_never_the_first_phase():
    assert sap.PHASES[0] == "contract_and_engine_parity"
    assert sap.PHASES.index("risk_sweep_and_monte_carlo") > sap.PHASES.index(
        "sealed_test_and_cost_stress")
