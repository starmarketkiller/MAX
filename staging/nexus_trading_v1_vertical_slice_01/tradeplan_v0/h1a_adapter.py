"""h1a_adapter.py - collega il decisore H1_A esistente (decision_engine.engine.evaluate_bar) al TradePlan v0.

Non introduce regole di trading: usa solo i campi gia' presenti nel record di decisione H1_A:
  * evidenze = (1) il livello Donchian N=20 PREESISTENTE (calcolato su barre strettamente precedenti): noto e usabile
    dall'apertura della barra del segnale (available_at == valid_from == bar_epoch); (2) l'evento di sweep/reclaim,
    noto solo alla chiusura della barra del segnale (usa high/low/close di quella barra);
  * decision_at = chiusura della barra del segnale (= causal_timestamp del record);
  * stop = sweep_extreme -/+ avg_spread (sweep_buffer_used), come da STRATEGY_CONTRACT_H1_A;
  * target = entry_reference_price +/- 2R (2R fisso, come da contratto: parametro congelato, non una scoperta).
Il riempimento reale (barra successiva + slippage) resta del paper engine: il piano e' un'intenzione, non un fill.
Il decisore e' un'interfaccia: qualunque funzione decide(bar-context) -> record H1_A-compatibile puo' sostituirlo
(baseline deterministica oggi, Jarvis in futuro). Nessun collegamento a esecuzione: mode PAPER_ONLY, execution_authorized False.
"""
from __future__ import annotations

import tradeplan as tp

BAR_SECONDS_H4 = 4 * 3600
RISK_MULTIPLE = 2.0   # parametro congelato dal contratto H1_A (STRATEGY_CONTRACT_H1_A.md), non ottimizzato


def level_evidence_record(decision_record: dict) -> dict:
    detail = decision_record["candidate_detail"]
    side = "LOW" if detail["direction"] == "LONG" else "HIGH"
    open_ = int(decision_record["bar_epoch"])
    return {"structure_id": "H1A_DONCHIAN_N20_%s:%d" % (side, open_), "structure_type": "PREEXISTING_LEVEL",
            "available_at": open_, "valid_from": open_, "level": detail["level"], "anchor_points": [], "invalidations": []}


def trigger_evidence_record(decision_record: dict, bar_seconds: int = BAR_SECONDS_H4) -> dict:
    """L'evento di sweep/reclaim usa high/low/close della barra del segnale: e' conoscibile solo alla sua chiusura."""
    open_ = int(decision_record["bar_epoch"]); close = open_ + bar_seconds
    return {"structure_id": "H1A_SWEEP_RECLAIM_EVENT:%d" % open_, "structure_type": "TRIGGER_EVENT",
            "available_at": close, "valid_from": close, "anchor_points": [], "invalidations": []}


def to_trade_plan_or_wait(decision_record: dict, bar_seconds: int = BAR_SECONDS_H4) -> tuple[dict, list[dict]]:
    """Ritorna (record, evidenze). Per BUY/SELL non vetoati: TradePlan v0; altrimenti record WAIT. Nessuna eccezione sui dati."""
    decision_at = int(decision_record["bar_epoch"]) + bar_seconds
    common = dict(strategy_id=decision_record["strategy_id"], strategy_version=decision_record["strategy_version"],
                  symbol=decision_record["symbol"], timeframe=decision_record["timeframe"], decision_at=decision_at)
    if decision_record["h1a_decision"] not in ("BUY", "SELL") or not decision_record.get("candidate_detail"):
        return tp.make_wait_record(reason_codes=[decision_record["h1a_reason_code"]], **common), []
    d = decision_record["candidate_detail"]
    buf = float(decision_record.get("sweep_buffer_used") or 0.0)
    ref = float(d["entry_reference_price"])
    stop = float(d["sweep_extreme"]) - buf if d["direction"] == "LONG" else float(d["sweep_extreme"]) + buf
    risk = abs(ref - stop)
    target = ref + RISK_MULTIPLE * risk if d["direction"] == "LONG" else ref - RISK_MULTIPLE * risk
    evidence = [level_evidence_record(decision_record), trigger_evidence_record(decision_record, bar_seconds)]
    plan = tp.make_trade_plan(direction=d["direction"], entry_reference_price=ref, stop_price=stop, target_price=target,
                              evidence=evidence, reason_codes=[decision_record["h1a_reason_code"]], **common)
    return plan, evidence
