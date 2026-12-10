"""Test deterministici del contratto temporale e del TradePlan v0 (sintetici, nessun dato reale, nessun I/O)."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tradeplan_v0"))
import temporal as tm  # noqa: E402
import tradeplan as tp  # noqa: E402


def rec(sid="S1", av=100, vf=200, inv=None, anchors=None):
    r = {"structure_id": sid, "available_at": av, "valid_from": vf,
         "anchor_points": anchors if anchors is not None else [{"t_extreme": 40, "t_available": 80}, {"t_extreme": 60, "t_available": av}]}
    if inv is not None:
        r["invalidated_at"] = inv
    return r


def plan(records, decision_at=300, direction="LONG", **kw):
    base = dict(strategy_id="H1_A", strategy_version="H1_A_V1", symbol="XAUUSD", timeframe="H4", direction=direction, decision_at=decision_at,
                entry_reference_price=100.0, stop_price=98.0 if direction == "LONG" else 102.0, target_price=104.0 if direction == "LONG" else 96.0,
                evidence=records, reason_codes=["SWEEP_RECLAIM"])
    base.update(kw)
    return tp.make_trade_plan(**base)


# ---- visibilita' e stati
def test_unknown_before_available():
    assert tm.status_at(rec(), 99) == tm.UNKNOWN and not tm.visible_at(rec(), 99)


def test_visible_from_available_inclusive_but_not_usable():
    r = rec()
    assert tm.visible_at(r, 100) and tm.status_at(r, 100) == tm.KNOWN_NOT_USABLE and not tm.usable_at(r, 100)


def test_usable_from_valid_from_inclusive():
    r = rec()
    assert tm.status_at(r, 199) == tm.KNOWN_NOT_USABLE and tm.usable_at(r, 200)


def test_invalidated_from_instant_and_remains_visible():
    r = rec(inv=250)
    assert tm.usable_at(r, 249) and tm.status_at(r, 250) == tm.INVALIDATED and tm.visible_at(r, 250) and not tm.usable_at(r, 250)


# ---- ordine neutro: TE-07 (valid_from <= available_at) ammesso e la decisione deve superare ENTRAMBI
def test_convention_labels():
    assert tm.convention(rec(av=100, vf=200)) == "AVAILABLE_BEFORE_VALID"
    assert tm.convention(rec(av=200, vf=200)) == "SAME"
    assert tm.convention(rec(av=200, vf=100)) == "VALID_BEFORE_AVAILABLE"


def test_te07_ordering_decision_between_the_two_is_a_violation():
    r = rec(av=200, vf=100, anchors=[{"t_extreme": 40, "t_available": 90}])
    codes = [c for (_a, _b, c) in tm.check_decisions([{"id": "d", "decision_at": 150, "structure_ids": ["S1"]}], [r])]
    assert codes == [tm.USED_BEFORE_AVAILABLE]          # la vecchia regola 'decision_at < valid_from' NON lo avrebbe visto
    assert not tm.usable_at(r, 150) and tm.usable_at(r, 200)


def test_standard_ordering_flags_before_valid_from_only_when_available():
    r = rec(av=100, vf=200)
    assert [c for (_a, _b, c) in tm.check_decisions([{"id": "d", "decision_at": 150, "structure_ids": ["S1"]}], [r])] == [tm.USED_BEFORE_VALID_FROM]
    assert sorted(c for (_a, _b, c) in tm.check_decisions([{"id": "d", "decision_at": 50, "structure_ids": ["S1"]}], [r])) == sorted([tm.USED_BEFORE_AVAILABLE, tm.USED_BEFORE_VALID_FROM])


def test_decision_after_invalidation_and_unknown_structure():
    r = rec(inv=250)
    out = tm.check_decisions([{"id": "d", "decision_at": 260, "structure_ids": ["S1", "NOPE"]}], [r])
    assert (("d", "S1", tm.USED_AFTER_INVALIDATION) in out) and (("d", "NOPE", tm.STRUCTURE_UNKNOWN) in out)


def test_valid_decision_has_no_violations():
    assert tm.check_decisions([{"id": "d", "decision_at": 200, "structure_ids": ["S1"]}], [rec()]) == []


# ---- coerenza record e retrodatazione
def test_record_anchor_known_before_extreme():
    assert "ANCHOR_KNOWN_BEFORE_EXTREME" in tm.check_record(rec(anchors=[{"t_extreme": 90, "t_available": 80}]))


def test_record_available_before_last_anchor():
    assert "AVAILABLE_AT_BEFORE_LAST_ANCHOR" in tm.check_record(rec(av=70, anchors=[{"t_extreme": 40, "t_available": 80}]))


def test_record_invalidated_before_usable():
    assert "INVALIDATED_BEFORE_USABLE" in tm.check_record(rec(inv=150))


def test_record_non_integer_times_rejected():
    r = rec(); r["available_at"] = 100.5
    assert "MISSING_OR_NON_INTEGER_AVAILABLE_AT" in tm.check_record(r)
    r2 = rec(); r2["valid_from"] = True
    assert "MISSING_OR_NON_INTEGER_VALID_FROM" in tm.check_record(r2)


def test_clean_record_has_no_violations():
    assert tm.check_record(rec()) == []


def test_no_backdating_of_confirmation():
    p = rec(av=100, vf=200)
    assert tm.check_no_backdating(p, rec(av=90, vf=200)) == ["AVAILABLE_AT_BACKDATED"]
    assert tm.check_no_backdating(p, rec(av=100, vf=150)) == ["VALID_FROM_BACKDATED"]
    assert tm.check_no_backdating(p, rec(av=100, vf=200)) == []
    assert tm.check_no_backdating(p, rec(av=120, vf=220)) == []        # una correzione in avanti non e' retrodatazione


def test_published_invalidation_cannot_be_altered():
    p = rec(inv=250)
    assert tm.check_no_backdating(p, rec(inv=240)) == ["PUBLISHED_INVALIDATION_ALTERED"]
    assert tm.check_no_backdating(p, rec()) == ["PUBLISHED_INVALIDATION_ALTERED"]


# ---- TradePlan v0
def test_valid_long_and_short_plans():
    for d in ("LONG", "SHORT"):
        recs = [rec()]
        p = plan(recs, direction=d)
        assert tp.validate_trade_plan(p, recs) == [] and p["mode"] == "PAPER_ONLY" and p["execution_authorized"] is False and p["reward_risk"] == 2.0


def test_plan_id_is_deterministic_and_content_bound():
    recs = [rec()]
    assert plan(recs)["plan_id"] == plan(recs)["plan_id"]
    assert plan(recs, decision_at=301)["plan_id"] != plan(recs)["plan_id"]


def test_plan_before_available_or_valid_from_is_rejected():
    recs = [rec()]
    assert tm.USED_BEFORE_AVAILABLE in tp.validate_trade_plan(plan(recs, decision_at=50), recs)
    assert tm.USED_BEFORE_VALID_FROM in tp.validate_trade_plan(plan(recs, decision_at=150), recs)


def test_plan_after_invalidation_is_rejected():
    recs = [rec(inv=250)]
    assert tm.USED_AFTER_INVALIDATION in tp.validate_trade_plan(plan(recs, decision_at=260), recs)


def test_plan_without_evidence_rejected():
    assert tp.NO_EVIDENCE in tp.validate_trade_plan(plan([]), [])


def test_plan_with_unknown_structure_rejected():
    recs = [rec()]
    p = plan(recs); p["evidence_refs"][0]["structure_id"] = "GHOST"; p["plan_id"] = tp.plan_id_of(p)
    assert tm.STRUCTURE_UNKNOWN in tp.validate_trade_plan(p, recs)


def test_evidence_drift_detects_backdated_copy():
    recs = [rec(av=100, vf=200)]
    p = plan(recs); p["evidence_refs"][0]["available_at"] = 10; p["plan_id"] = tp.plan_id_of(p)
    assert tp.EVIDENCE_DRIFT in tp.validate_trade_plan(p, recs)


def test_tampered_plan_id_rejected():
    recs = [rec()]
    p = plan(recs); p["target_price"] = 110.0
    assert tp.PLAN_ID_MISMATCH in tp.validate_trade_plan(p, recs)


def test_execution_and_mode_are_locked():
    recs = [rec()]
    p = plan(recs); p["execution_authorized"] = True
    assert tp.EXECUTION_FORBIDDEN in tp.validate_trade_plan(p, recs)
    q = plan(recs); q["mode"] = "LIVE"
    assert tp.BAD_MODE in tp.validate_trade_plan(q, recs)


def test_bad_geometry_and_prices():
    recs = [rec()]
    assert tp.BAD_GEOMETRY in tp.validate_trade_plan(plan(recs, stop_price=101.0), recs)                    # LONG con stop sopra l'entrata
    assert tp.BAD_GEOMETRY in tp.validate_trade_plan(plan(recs, direction="SHORT", target_price=101.0), recs)
    assert tp.BAD_PRICE in tp.validate_trade_plan(plan(recs, stop_price=-1.0), recs)
    assert tp.BAD_PRICE in tp.validate_trade_plan(plan(recs, target_price=float("nan")), recs)
    assert tp.BAD_PRICE in tp.validate_trade_plan(plan(recs, target_price=float("inf")), recs)
    assert tp.BAD_GEOMETRY in tp.validate_trade_plan(plan(recs, stop_price=100.0), recs)                    # rischio nullo


def test_bad_direction_and_schema_and_expiry():
    recs = [rec()]
    assert tp.BAD_DIRECTION in tp.validate_trade_plan(plan(recs, direction="WAIT"), recs)
    assert tp.validate_trade_plan({"schema": "x"}, recs) == [tp.BAD_SCHEMA]
    assert tp.validate_trade_plan(None, recs) == [tp.BAD_SCHEMA]
    assert tp.BAD_EXPIRY in tp.validate_trade_plan(plan(recs, expires_at=300), recs)
    assert tp.validate_trade_plan(plan(recs, expires_at=301), recs) == []


def test_wait_is_a_record_not_a_plan():
    w = tp.make_wait_record(strategy_id="H1_A", strategy_version="H1_A_V1", symbol="XAUUSD", timeframe="H4", decision_at=300, reason_codes=["NO_CANDIDATE"])
    assert w["decision"] == "WAIT" and not any(k in w for k in ("entry_reference_price", "stop_price", "target_price", "volume"))
    assert tp.validate_trade_plan(w, []) == [tp.BAD_SCHEMA]


def test_validation_does_not_mutate_inputs():
    recs = [rec(inv=250)]
    p = plan(recs)
    before = (copy.deepcopy(p), copy.deepcopy(recs))
    tp.validate_trade_plan(p, recs)
    assert (p, recs) == before


def test_plan_id_is_bound_to_the_evidence_used():
    r1, r2 = rec("S1"), rec("S2")
    assert plan([r1])["plan_id"] != plan([r1, r2])["plan_id"]
    assert plan([r1])["plan_id"] != plan([rec("S1", av=100, vf=201)])["plan_id"]
