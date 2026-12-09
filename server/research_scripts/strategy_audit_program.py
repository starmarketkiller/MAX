#!/usr/bin/env python3
"""Ordine e checkpoint del programma strategy-by-strategy su XAUUSD.

La coda comprende l'unione delle strategie del motore research e del registro
live. ELLIOTT resta visibile e bloccata: non viene fatta sparire solo perche'
oggi non ha una funzione Python equivalente.
"""
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt


OUT_PATH = "server/data_cache/strategy_audit_program_v1.json"

# MACD e TSI sono i due candidati gia' aperti dalla ricerca del 05/08. Dopo
# questi due si conserva l'ordine dichiarato da STRATEGIES, senza cherry-pick.
STRATEGY_AUDIT_ORDER = (
    "MACD", "TSI",
    "SCALP_EMA", "SCALP_BB_FADE", "SCALP_RSI_SNAP", "SCALP_RANGE_BRK",
    "EMA_PULLBACK", "RSI_DIV", "BREAKOUT_ACC", "ADX_RSI", "BOLLINGER",
    "BB_SQUEEZE", "ICHIMOKU", "LONDON_BO", "RANGE_FADE", "SAR",
    "BJORGUM", "ORDER_BLOCK", "OB_MIT", "FVG_CONT", "FVG_MIT", "IFVG",
    "LIQ_SWEEP", "TURTLE_SOUP", "STRUCT_REACT", "MALAYSIAN_SNR",
    "OTE_CONT", "DISP_REBAL", "THREE_BAR_DELIVERY_BREAK", "WEEKLY_EXP",
    "LIQ_VOID", "SH_BMS_RTO", "SMS_BMS_RTO", "AMD_CONT", "AMD_REVERSAL",
    "JUDAS_SWING", "LDN_REVERSAL", "NY_REVERSAL", "PO3", "SILVER_BULLET",
    "ELLIOTT",
)

# MASTER-UNIFICATION-01: varianti di ricerca presenti in STRATEGIES del candidato e non nella coda d8 (V2, finestre CHoCH,
# benchmark, stadi Malaysian). Accodate in coda come PENDING: NESSUNA priorita' decisa, nessun esito attribuito, nessuna
# abilitazione. Servono solo a mantenere vero l'invariante di validate_order() (coda == STRATEGIES + ELLIOTT).
UNSCHEDULED_RESEARCH_VARIANTS = (
    "CISD_TRUE",
    "CRT",
    "CRT_MINSTOP_FILTER",
    "DARVAS_BOX",
    "DONCHIAN_TURTLE",
    "EMA_CROSS_BENCHMARK",
    "FVG_CONT_V2",
    "FVG_MIT_WINDOW",
    "IFVG_CHOCH_WINDOW",
    "MALAYSIAN_SNR_BREAKOUT",
    "MALAYSIAN_SNR_V2_RETEST",
    "MALAYSIAN_SNR_V2_RETEST_OUTRANGE",
    "MALAYSIAN_SNR_V2_STAGE1",
    "MALAYSIAN_SNR_V2_STAGE3",
    "NY_REVERSAL_CHOCH_WINDOW",
    "ORDER_BLOCK_V2",
    "OTE_CONT_V2",
    "SAR_ADX20",
    "SAR_FLIP",
    "SH_BMS_RTO_V2",
    "SILVER_BULLET_V2",
    "SMS_BMS_RTO_CHOCH_WINDOW",
    "TSI_EXTREME",
    "TURTLE_SOUP_CHOCH",
    "TURTLE_SOUP_CHOCH_DBLBODY",
    "TURTLE_SOUP_CHOCH_NEAR",
    "VOLATILITY_BREAKOUT_CONFIRMED",
    "Z_SCORE_BREAKOUT",
)
STRATEGY_AUDIT_ORDER = STRATEGY_AUDIT_ORDER + UNSCHEDULED_RESEARCH_VARIANTS

PHASES = (
    "contract_and_engine_parity",
    "web_challenger_discovery",
    "signal_census_and_blockers",
    "naked_edge_at_one_percent",
    "train_only_management_search",
    "validation_gate",
    "sealed_test_and_cost_stress",
    "broker_feasibility_from_200_eur",
    "risk_sweep_and_monte_carlo",
)


def validate_order():
    """Fail fast se una strategia viene aggiunta/rimossa senza aggiornare la coda."""
    if len(STRATEGY_AUDIT_ORDER) != len(set(STRATEGY_AUDIT_ORDER)):
        raise RuntimeError("strategie duplicate nella coda di audit")
    queued_research = set(STRATEGY_AUDIT_ORDER) - {"ELLIOTT"}
    implemented = set(bt.STRATEGIES)
    if queued_research != implemented:
        missing = sorted(implemented - queued_research)
        unexpected = sorted(queued_research - implemented)
        raise RuntimeError(
            f"coda non allineata: missing={missing}, unexpected={unexpected}")


def build_program():
    validate_order()
    rows = []
    for index, strategy in enumerate(STRATEGY_AUDIT_ORDER, start=1):
        status = "PENDING"
        reason = None
        completed_phases = []
        if strategy == "MACD":
            status = "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
            completed_phases = list(PHASES[:6])
            reason = (
                "validation positiva ma solo 10 trade su 500 barre; "
                "serve uno storico H4 piu' lungo prima di aprire il test")
        elif strategy == "TSI":
            status = "REJECTED_VALIDATION_EDGE"
            completed_phases = list(PHASES[:6])
            reason = (
                "miglior challenger SD_TSI: TRAIN PF 1.86, ma VALIDATION "
                "PF 0.81 ed expectancy -0.102R; test non aperto")
        elif strategy == "SCALP_EMA":
            status = "REJECTED_TEST_EDGE_ON_H4_PROXY"
            completed_phases = list(PHASES[:7])
            reason = (
                "research-only e priva di storico M15/M30 lungo; sul proxy H4 "
                "TRAIN/VALIDATION passano ma TEST PF 0.17, expectancy -0.754R")
        elif strategy == "SCALP_BB_FADE":
            status = "REJECTED_VALIDATION_EDGE"
            completed_phases = list(PHASES[:6])
            reason = (
                "challenger true re-entry 50/2.1 vince TRAIN (PF 1.25), "
                "ma VALIDATION ha 14 trade, PF 0.50 ed expectancy -0.404R")
        elif strategy == "SCALP_RSI_SNAP":
            status = "PAUSED_INSUFFICIENT_TRAIN_SAMPLE"
            completed_phases = list(PHASES[:4])
            reason = (
                "failure swing Wilder ha TRAIN PF 1.57 e +0.303R, ma solo "
                "26 trade; gestione e holdout non aperti")
        elif strategy == "SCALP_RANGE_BRK":
            status = "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
            completed_phases = list(PHASES[:6])
            reason = (
                "challenger breakout 55 barre: TRAIN PF 1.26; VALIDATION "
                "PF 3.65 e +0.958R ma solo 12 trade; test non aperto")
        elif strategy == "EMA_PULLBACK":
            status = "PAUSED_INSUFFICIENT_TRAIN_SAMPLE"
            completed_phases = list(PHASES[:4])
            reason = (
                "dopo fix parita' impulso shift 2..12 tutte le quattro forme "
                "sono positive sul TRAIN, ma la migliore ha solo 26 trade; "
                "gestione e holdout non aperti")
        elif strategy == "RSI_DIV":
            status = "REJECTED_VALIDATION_EDGE"
            completed_phases = list(PHASES[:6])
            reason = (
                "baseline live a lag fisso vince TRAIN H1 (46 trade, PF 1.15), "
                "ma VALIDATION ha 22 trade, PF 0.79 ed expectancy -0.165R; "
                "il trailing live fallisce gia' sul TRAIN (PF 0.50)")
        elif strategy == "BREAKOUT_ACC":
            status = "PAUSED_INSUFFICIENT_TEST_SAMPLE"
            completed_phases = list(PHASES[:7])
            reason = (
                "Donchian 55 con profilo EMA200/trailing: TRAIN 42 trade, "
                "PF 1.46; VALIDATION 16 trade, PF 1.23; TEST PF 4.83 ma "
                "solo 14 trade. Il gate rischio/broker resta chiuso")
        elif strategy == "ADX_RSI":
            status = "REJECTED_TRAIN_EDGE"
            completed_phases = list(PHASES[:4])
            reason = (
                "dopo il fix del seed Wilder nessuna delle sei forme "
                "predefinite supera il TRAIN: baseline 62 trade, PF 0.91 e "
                "-0.053R; il long-only reale aggiunge BUY prima bloccati e "
                "resta negativo (37 trade, PF 0.95). Holdout non aperti")
        elif strategy == "BOLLINGER":
            status = "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
            completed_phases = list(PHASES[:6])
            reason = (
                "long-only con target banda opposta: TRAIN 36 trade, PF 1.44; "
                "VALIDATION PF 3.59 e +1.769R ma solo 7 trade. Test non aperto")
        elif strategy == "BB_SQUEEZE":
            status = "REJECTED_TRAIN_EDGE"
            completed_phases = list(PHASES[:4])
            reason = (
                "proxy Python sostituito con la macchina a stati MQL5; live "
                "17 trade TRAIN, PF 0.69 e -0.314R. Tutte le cinque forme "
                "restano negative; holdout non aperti")
        elif strategy == "ICHIMOKU":
            status = "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
            completed_phases = list(PHASES[:6])
            reason = (
                "stato completo Ichimoku con EMA200: TRAIN 35 trade, PF 2.08; "
                "VALIDATION PF 2.29 e +0.899R ma solo 14 trade. Il trailing "
                "globale fallisce sul TRAIN; test non aperto")
        elif strategy == "LONDON_BO":
            status = "REJECTED_TRAIN_EDGE"
            completed_phases = list(PHASES[:4])
            reason = (
                "corretto il contratto live D1->H1 e il range Asia a [00,07); "
                "tutte le sei forme preregistrate falliscono il TRAIN. Live "
                "26 trade, PF 0.88 e -0.099R; SELL-only post-hoc positivo ma "
                "solo 12 trade e non ammesso agli holdout")
        elif strategy == "RANGE_FADE":
            status = "REJECTED_TRAIN_EDGE"
            completed_phases = list(PHASES[:4])
            reason = (
                "proxy Bollinger sostituito col vero state machine MQL e "
                "SL/TP strutturale: solo 2 segnali in 10 anni. Il TRAIN live "
                "ha 1 trade perdente; anche l'ablation post-hoc piu' libera "
                "fa 44 trade, PF 0.52 e -0.404R")
        elif strategy == "SAR":
            status = "PAUSED_INSUFFICIENT_VALIDATION_SAMPLE"
            completed_phases = list(PHASES[:6])
            reason = (
                "lo stato live H4 fallisce il TRAIN (93 trade, PF 0.94); "
                "il flip SAR con EMA9/21 e gestione SL2/TP3 passa TRAIN "
                "(36 trade, PF 1.54) e VALIDATION (PF 7.00), ma con soli "
                "10 trade. Test non aperto e forma live messa in pausa")
        elif strategy == "BJORGUM":
            status = "PROVISIONAL_RESEARCH_PASS_BROKER_SPEC_UNVERIFIED"
            completed_phases = list(PHASES)
            reason = (
                "il bounce live fallisce il TRAIN (74 trade, PF 0.75); il "
                "breakout 30 barre SL1/TP2 passa TRAIN 59/PF1.47, VALIDATION "
                "18/PF1.80, TEST 16/PF1.74 e stress PF1.61. Il 5% passa i "
                "gate solo assumendo volume minimo/step 0.001; con 0.01 il "
                "rischio minimo e' 18.5-24.8%. Serve export simbolo broker "
                "e storico H4 indipendente piu' lungo prima del live")
        elif strategy == "ORDER_BLOCK":
            status = "REJECTED_TRAIN_EDGE"
            completed_phases = list(PHASES[:4])
            reason = (
                "corretti indice displacement, origine obbligatoria, timing "
                "rejection e falso proxy H1; il core D1 apre 23/23 eventi "
                "sul dataset completo ma sul TRAIN fa 10 trade, PF 0.33. "
                "Tutte le sei forme congelate sono negative; holdout chiusi")
        elif strategy == "OB_MIT":
            status = "REJECTED_TRAIN_EDGE_NXR_PATH_UNVALIDATED"
            completed_phases = list(PHASES[:4])
            reason = (
                "riparati fallback NXR-off, selector20, consumo one-shot e "
                "profilo SL1.5/TP4; il base apre 21/23 segnali ma sul TRAIN "
                "fa 10 trade, PF 0.31. Tutte le forme sono negative; NXR ON "
                "resta separato e richiede storico M15+H1 lungo")
        elif strategy == "FVG_CONT":
            status = "REJECTED_TEST_EDGE_PRODUCTION_H1_UNVALIDATED"
            completed_phases = list(PHASES[:7])
            reason = (
                "rimosso il falso H1 sintetico H4x4, aggiunto il gate reaction "
                "e corretto il trailing M15->TF profilo. Il challenger D1 "
                "passa TRAIN 51/PF1.61 e VALIDATION 25/PF1.27, ma fallisce "
                "TEST 21/PF0.67 e stress PF0.63. Il vero H1 fa PF1.75 su "
                "soli 22 trade recenti gia' holdout: live e rischio 5% chiusi")
        elif strategy == "FVG_MIT":
            status = "REJECTED_VALIDATION_EDGE_NXR_PATH_UNVALIDATED"
            completed_phases = list(PHASES[:6])
            reason = (
                "separati rigetto D1, BID della giornata successiva e path "
                "NXR M15/H1. Il base open-only fa 18 trade/PF0.82 sul TRAIN. "
                "Il challenger stateful CE passa TRAIN 35/PF2.26, ma fallisce "
                "VALIDATION 12/PF0.75 con expectancy negativa; TEST sigillato")
        elif strategy == "IFVG":
            status = "PAUSED_INSUFFICIENT_TRAIN_SAMPLE_NXR_PATH_UNVALIDATED"
            completed_phases = list(PHASES[:4])
            reason = (
                "corretto il Pine in ritardo di una H4 e separato NXR. Su "
                "319 gap base, 16 invalidazioni passano la reazione ma il "
                "CHoCH same-bar ne lascia una. Le forme stateful con almeno "
                "30 trade sono <=PF1 sul TRAIN; le positive hanno 3-9 trade. "
                "Validation/test e rischio 5% restano chiusi")
        elif strategy == "LIQ_SWEEP":
            status = "REJECTED_TEST_EDGE_LONG_ONLY_POSTHOC_UNVALIDATED"
            completed_phases = list(PHASES[:7])
            reason = (
                "corretto il livello D1 same-bar impossibile e il Pine in "
                "ritardo. Il base passa TRAIN 47/PF1.15; l'overlay live "
                "selezionato passa VALIDATION 23/PF1.39 ma fallisce TEST "
                "21/PF0.44 e stress0.41, soprattutto SELL. Long-only e' "
                "post-hoc e richiede un nuovo holdout; rischio 5% chiuso")
        elif strategy == "TURTLE_SOUP":
            status = "IN_PROGRESS"
        elif strategy == "ELLIOTT":
            status = "BLOCKED_MISSING_RESEARCH_IMPLEMENTATION"
            reason = "presente nel registro live, assente da backtest.STRATEGIES"
        rows.append({
            "order": index,
            "strategy": strategy,
            "status": status,
            "completed_phases": completed_phases,
            "blocker": reason,
        })
    return {
        "schema_version": 1,
        "purpose": "sequential XAUUSD strategy potential audit",
        "selection_rule": "one strategy at a time; train selects; validation gates; test never selects",
        "symbol": "XAUUSD",
        "start_equity_eur": 200.0,
        "leverage_assumption": 500.0,
        "risk_is_tested_after_edge": True,
        "phases": list(PHASES),
        "strategies": rows,
    }


def main():
    artifact = build_program()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
