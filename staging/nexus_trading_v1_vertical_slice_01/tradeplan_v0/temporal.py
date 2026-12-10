"""temporal.py - contratto temporale NEXUS (v1), neutro rispetto all'ordine tra available_at e valid_from.

Regole (decise dall'owner, 2026-12-10):
  * una struttura puo' essere VISUALIZZATA come conosciuta solo da available_at (inclusivo);
  * puo' essere USATA operativamente solo se decision_at >= available_at E decision_at >= valid_from
    e la struttura non risulta invalidata alla data della decisione;
  * le conferme non si retrodatano (un record pubblicato non puo' spostare available_at/valid_from
    in avanti nel tempo passato, ne' modificare un invalidated_at gia' pubblicato).
Il modulo NON impone available_at < valid_from: le due convenzioni documentate (TE-03: available_at < valid_from;
TE-07 esempio: valid_from > available_at, testo: available_at >= valid_from) sono entrambe ammesse, perche' la
regola d'uso richiede il massimo dei due. Istanti = interi comparabili (epoch s o ms, ma omogenei).
Nessun I/O, nessuna dipendenza, nessun orario di sistema: puro e deterministico.
"""
from __future__ import annotations

from typing import Any, Iterable

UNKNOWN = "UNKNOWN"                      # T < available_at: non ancora conoscibile
KNOWN_NOT_USABLE = "KNOWN_NOT_USABLE"    # nota, ma non ancora usabile (T < valid_from)
USABLE = "USABLE"
INVALIDATED = "INVALIDATED"              # T >= invalidated_at: storicizzata, non usabile

USED_BEFORE_AVAILABLE = "USED_BEFORE_AVAILABLE"
USED_BEFORE_VALID_FROM = "USED_BEFORE_VALID_FROM"
USED_AFTER_INVALIDATION = "USED_AFTER_INVALIDATION"
STRUCTURE_UNKNOWN = "STRUCTURE_UNKNOWN"


def _is_t(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def times(rec: dict) -> dict:
    """Estrae gli istanti di un record (campo invalidated_at diretto oppure primo di rec['invalidations'])."""
    inv = rec.get("invalidated_at")
    if inv is None:
        cand = [x.get("invalidated_at") for x in rec.get("invalidations", []) if isinstance(x, dict) and x.get("invalidated_at") is not None]
        inv = min(cand) if cand else None
    anchors = rec.get("anchor_points") or []
    origin = rec.get("origin_at")
    if origin is None and anchors:
        origin = min(a["t_extreme"] for a in anchors)
    return {"origin_at": origin, "available_at": rec.get("available_at"), "valid_from": rec.get("valid_from"), "invalidated_at": inv}


def status_at(rec: dict, T: int) -> str:
    t = times(rec)
    if T < t["available_at"]:
        return UNKNOWN
    if t["invalidated_at"] is not None and T >= t["invalidated_at"]:
        return INVALIDATED
    if T < t["valid_from"]:
        return KNOWN_NOT_USABLE
    return USABLE


def visible_at(rec: dict, T: int) -> bool:
    """Visualizzabile come conosciuta (anche se storicizzata/invalidata): solo da available_at."""
    return T >= times(rec)["available_at"]


def usable_at(rec: dict, decision_at: int) -> bool:
    return status_at(rec, decision_at) == USABLE


def check_record(rec: dict) -> list[str]:
    """Coerenza interna di un record; non impone l'ordine tra available_at e valid_from."""
    v: list[str] = []
    t = times(rec)
    for k in ("available_at", "valid_from"):
        if not _is_t(t[k]):
            v.append("MISSING_OR_NON_INTEGER_" + k.upper())
    if v:
        return v
    for a in rec.get("anchor_points") or []:
        if not (a["t_extreme"] <= a["t_available"]):
            v.append("ANCHOR_KNOWN_BEFORE_EXTREME")
    if rec.get("anchor_points") and not max(a["t_available"] for a in rec["anchor_points"]) <= t["available_at"]:
        v.append("AVAILABLE_AT_BEFORE_LAST_ANCHOR")
    if t["origin_at"] is not None and t["origin_at"] > t["available_at"]:
        v.append("ORIGIN_AFTER_AVAILABLE")
    if t["invalidated_at"] is not None and t["invalidated_at"] < max(t["available_at"], t["valid_from"]):
        v.append("INVALIDATED_BEFORE_USABLE")
    return v


def convention(rec: dict) -> str:
    t = times(rec)
    return "AVAILABLE_BEFORE_VALID" if t["available_at"] < t["valid_from"] else ("SAME" if t["available_at"] == t["valid_from"] else "VALID_BEFORE_AVAILABLE")


def check_decisions(decisions: Iterable[dict], records: Iterable[dict]) -> list[tuple]:
    """decisions: [{id, decision_at, structure_ids}] -> [(decision_id, structure_id, codice)]. Elenca tutte le violazioni."""
    by = {r["structure_id"]: r for r in records}
    out: list[tuple] = []
    for d in decisions:
        for sid in d["structure_ids"]:
            r = by.get(sid)
            if r is None:
                out.append((d["id"], sid, STRUCTURE_UNKNOWN))
                continue
            t, at = times(r), d["decision_at"]
            if at < t["available_at"]:
                out.append((d["id"], sid, USED_BEFORE_AVAILABLE))
            if at < t["valid_from"]:
                out.append((d["id"], sid, USED_BEFORE_VALID_FROM))
            if t["invalidated_at"] is not None and at >= t["invalidated_at"]:
                out.append((d["id"], sid, USED_AFTER_INVALIDATION))
    return out


def check_no_backdating(published: dict, revised: dict) -> list[str]:
    """Confronta due versioni dello stesso structure_id: la revisione non puo' retrodatare le conferme."""
    v: list[str] = []
    if published.get("structure_id") != revised.get("structure_id"):
        return ["DIFFERENT_STRUCTURE"]
    p, r = times(published), times(revised)
    if r["available_at"] < p["available_at"]:
        v.append("AVAILABLE_AT_BACKDATED")
    if r["valid_from"] < p["valid_from"]:
        v.append("VALID_FROM_BACKDATED")
    if p["invalidated_at"] is not None and r["invalidated_at"] != p["invalidated_at"]:
        v.append("PUBLISHED_INVALIDATION_ALTERED")
    return v
