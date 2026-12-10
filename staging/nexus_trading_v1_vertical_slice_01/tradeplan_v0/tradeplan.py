"""tradeplan.py - TradePlan v0: proiezione minima dei campi gia' presenti (record tentativo carta H1_A, scheda
decisione TE-08), NON un nuovo motore. Solo schema, validazione e costruzione deterministica.

Vincoli di progetto:
  * mode e' sempre PAPER_ONLY e execution_authorized e' sempre False: un TradePlan non e' un ordine e non si
    collega a nessun esecutore (trading live NO-GO);
  * ogni piano cita le strutture di evidenza (structure_id + available_at/valid_from copiati) e deve poter
    essere usato alla sua decision_at secondo il contratto temporale (temporal.py);
  * la decisione WAIT non e' un TradePlan: si registra come record di decisione (nessun prezzo, nessun volume);
  * il decisore e' un'interfaccia: baseline deterministica oggi, Jarvis in futuro dietro la stessa firma
    (decide(context) -> decision), senza modificare questo schema.
Nessun I/O, nessun orario di sistema, nessuna dipendenza.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import temporal as tm

SCHEMA = "nexus.tradeplan.v0"
MODE = "PAPER_ONLY"
DIRECTIONS = ("LONG", "SHORT")

BAD_SCHEMA = "BAD_SCHEMA"
BAD_DIRECTION = "BAD_DIRECTION"
BAD_PRICE = "BAD_PRICE"
BAD_GEOMETRY = "BAD_GEOMETRY"
BAD_EXPIRY = "BAD_EXPIRY"
NO_EVIDENCE = "NO_EVIDENCE"
EVIDENCE_DRIFT = "EVIDENCE_DRIFT"
EXECUTION_FORBIDDEN = "EXECUTION_AUTHORIZED_FORBIDDEN"
BAD_MODE = "BAD_MODE"
PLAN_ID_MISMATCH = "PLAN_ID_MISMATCH"

_REQUIRED = ("schema", "plan_id", "strategy_id", "strategy_version", "symbol", "timeframe", "direction", "decision_at",
             "entry_reference_price", "stop_price", "target_price", "evidence_refs", "reason_codes", "mode", "execution_authorized")


def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def plan_id_of(plan: dict) -> str:
    core = {k: plan[k] for k in ("strategy_id", "strategy_version", "symbol", "timeframe", "direction", "decision_at",
                                 "entry_reference_price", "stop_price", "target_price", "evidence_refs")}
    return "TP0-" + hashlib.sha256(_canon(core).encode("utf-8")).hexdigest()[:16]


def evidence_ref(rec: dict) -> dict:
    t = tm.times(rec)
    return {"structure_id": rec["structure_id"], "available_at": t["available_at"], "valid_from": t["valid_from"]}


def make_trade_plan(*, strategy_id: str, strategy_version: str, symbol: str, timeframe: str, direction: str, decision_at: int,
                    entry_reference_price: float, stop_price: float, target_price: float, evidence: list[dict],
                    reason_codes: list[str], expires_at: int | None = None) -> dict:
    plan = {"schema": SCHEMA, "strategy_id": strategy_id, "strategy_version": strategy_version, "symbol": symbol, "timeframe": timeframe,
            "direction": direction, "decision_at": decision_at, "entry_reference_price": entry_reference_price, "stop_price": stop_price,
            "target_price": target_price, "evidence_refs": [evidence_ref(r) for r in evidence], "reason_codes": list(reason_codes),
            "expires_at": expires_at, "mode": MODE, "execution_authorized": False}
    plan["reward_risk"] = _rr(plan)
    plan["plan_id"] = plan_id_of(plan)
    return plan


def _rr(p: dict) -> float | None:
    try:
        risk = abs(p["entry_reference_price"] - p["stop_price"])
        return None if risk <= 0 else round(abs(p["target_price"] - p["entry_reference_price"]) / risk, 6)
    except Exception:
        return None


def validate_trade_plan(plan: dict, records: list[dict]) -> list[str]:
    """Elenco di codici di violazione (vuoto = piano ammissibile in modalita' carta). Non solleva eccezioni sui dati."""
    v: list[str] = []
    if not isinstance(plan, dict) or plan.get("schema") != SCHEMA or any(k not in plan for k in _REQUIRED):
        return [BAD_SCHEMA]
    if plan["mode"] != MODE:
        v.append(BAD_MODE)
    if plan["execution_authorized"] is not False:
        v.append(EXECUTION_FORBIDDEN)
    if plan["direction"] not in DIRECTIONS:
        v.append(BAD_DIRECTION)
    prices = [plan["entry_reference_price"], plan["stop_price"], plan["target_price"]]
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0 for x in prices):
        v.append(BAD_PRICE)
    elif plan["direction"] in DIRECTIONS:
        e, s, t = prices
        ok = (s < e < t) if plan["direction"] == "LONG" else (t < e < s)
        if not ok:
            v.append(BAD_GEOMETRY)
    if not tm._is_t(plan["decision_at"]):
        v.append(BAD_SCHEMA)
        return v
    if plan.get("expires_at") is not None and not (tm._is_t(plan["expires_at"]) and plan["expires_at"] > plan["decision_at"]):
        v.append(BAD_EXPIRY)
    refs = plan["evidence_refs"]
    if not refs:
        v.append(NO_EVIDENCE)
    by = {r["structure_id"]: r for r in records}
    for ref in refs:
        rec = by.get(ref.get("structure_id"))
        if rec is not None:
            t = tm.times(rec)
            if ref.get("available_at") != t["available_at"] or ref.get("valid_from") != t["valid_from"]:
                v.append(EVIDENCE_DRIFT)
    for (_d, _sid, code) in tm.check_decisions([{"id": plan["plan_id"], "decision_at": plan["decision_at"],
                                                 "structure_ids": [r.get("structure_id") for r in refs]}], records):
        v.append(code)
    if plan["plan_id"] != plan_id_of(plan):
        v.append(PLAN_ID_MISMATCH)
    return sorted(set(v))


def make_wait_record(*, strategy_id: str, strategy_version: str, symbol: str, timeframe: str, decision_at: int, reason_codes: list[str]) -> dict:
    """WAIT: registrato sempre, mai un TradePlan (nessun prezzo, nessun volume)."""
    return {"schema": "nexus.decision.v0", "decision": "WAIT", "strategy_id": strategy_id, "strategy_version": strategy_version,
            "symbol": symbol, "timeframe": timeframe, "decision_at": decision_at, "reason_codes": list(reason_codes)}
