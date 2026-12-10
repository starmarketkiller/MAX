"""Catena H1_A -> TradePlan v0 -> contratto temporale su dati reali di SVILUPPO (XAUUSD H4 2019-02..2022-02,
DISCOVERY_REUSE; il file esclude per costruzione l'holdout H006). Nessuna conclusione di redditivita'."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "tradeplan_v0"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import pytest  # noqa: E402
import h1a_adapter as ad  # noqa: E402
import temporal as tm  # noqa: E402
import tradeplan as tp  # noqa: E402
from data_layer.bar_store import BarStore  # noqa: E402
from replay import replay  # noqa: E402


@pytest.fixture(scope="module")
def chain():
    bars = BarStore().all_bars()
    decisions = replay.run_decisions_over(bars)
    out = [(d,) + ad.to_trade_plan_or_wait(d) for d in decisions]
    return bars, decisions, out


def test_every_bar_yields_a_plan_or_a_wait(chain):
    _b, decisions, out = chain
    assert len(out) == len(decisions) == 4808
    assert all(r["schema"] in (tp.SCHEMA, "nexus.decision.v0") for _d, r, _e in out)


def test_wait_records_have_no_prices_and_plans_match_candidates(chain):
    _b, decisions, out = chain
    cand = [d for d in decisions if d["h1a_decision"] in ("BUY", "SELL")]
    plans = [r for _d, r, _e in out if r["schema"] == tp.SCHEMA]
    assert len(plans) == len(cand) > 0
    assert all("stop_price" not in r for _d, r, _e in out if r["schema"] != tp.SCHEMA)


def test_all_plans_are_temporally_usable_and_paper_only(chain):
    _b, _dec, out = chain
    bad = {}
    for _d, r, ev in out:
        if r["schema"] != tp.SCHEMA:
            continue
        assert r["mode"] == "PAPER_ONLY" and r["execution_authorized"] is False
        for code in tp.validate_trade_plan(r, ev):
            bad[code] = bad.get(code, 0) + 1
    # i soli rifiuti ammessi sono geometrici (rischio nullo/negativo): mai temporali, mai di sicurezza
    assert set(bad) <= {tp.BAD_GEOMETRY}, bad


def test_decision_time_equals_causal_timestamp_of_the_record(chain):
    from datetime import datetime, timezone
    _b, _dec, out = chain
    for d, r, _e in out[:600]:
        iso = d["causal_timestamp"].replace("Z", "+00:00")
        assert int(datetime.fromisoformat(iso).astimezone(timezone.utc).timestamp()) == r["decision_at"]


def test_plans_are_deterministic(chain):
    _b, decisions, out = chain
    again = [ad.to_trade_plan_or_wait(d)[0] for d in decisions]
    assert [r for _d, r, _e in out] == again


def test_a_plan_moved_one_bar_earlier_is_rejected(chain):
    _b, _dec, out = chain
    d, r, ev = next((d, r, e) for d, r, e in out if r["schema"] == tp.SCHEMA and not tp.validate_trade_plan(r, e))
    early = dict(r, decision_at=r["decision_at"] - ad.BAR_SECONDS_H4)
    early["plan_id"] = tp.plan_id_of(early)
    assert tm.USED_BEFORE_AVAILABLE in tp.validate_trade_plan(early, ev)


def test_evidence_available_before_decision_for_all_plans(chain):
    _b, _dec, out = chain
    for _d, r, ev in out:
        if r["schema"] == tp.SCHEMA:
            assert all(e["available_at"] <= r["decision_at"] and e["valid_from"] <= r["decision_at"] for e in ev)
