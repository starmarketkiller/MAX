"""Convergence 02 / Mission D: Guided Collaboration pilot 08 ported to the master, hardened (TEAM_MESSAGE, append_once, atomic budget)."""
import sys
import threading
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import principal_admission as pa, service_delegation as sd  # noqa: E402
from jarvis_v1.operational_cycle import _manifest  # noqa: E402
from jarvis_v1.team_collaboration import EVENT_TYPE, MissionTeam, TeamExchange  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402


@pytest.fixture
def world(tmp_path):
    o = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    owner = pa.admit_from_session("synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": "team-conv02", "exp": time.time() + 300},
                                  kinds=["collaboration"])

    def create(tid):
        m = _manifest(dict(task_id=tid, title="Team evidence", objective="Compare evidence", fixture="report.xml", mission_id=tid))
        m.update(created_by=owner.subject, tenant_id=owner.tenant_id)
        tid, _ = o.submit_idempotent(m, idempotency_scope="team-test", idempotency_key=tid)
        rec = o.queue.claim_next("team-test")
        assert rec["task_id"] == tid
        return tid, rec["dispatch_claim"]["token"]

    tid, tok = create("TASK_TEAM_01")
    store = sd.DelegationStore(tmp_path / "delegations.json")
    team = MissionTeam(store, o.queue, owner, tid, tok, ["researcher", "analyst"])
    return o, owner, store, team, tid, tok


def test_roles_are_distinct_claim_bound_and_same_tenant(world):
    o, owner, store, t, tid, tok = world
    a, b = [t.admit(g.secret) for g in t.grants.values()]
    assert a.subject != b.subject and a.task_id == b.task_id == tid and a.tenant_id == b.tenant_id == owner.tenant_id


@pytest.mark.parametrize("roles", [[], ["a", "a"], ["r%d" % i for i in range(9)]])
def test_invalid_teams_are_refused(world, roles):
    o, owner, store, t, tid, tok = world
    with pytest.raises(ValueError):
        MissionTeam(store, o.queue, owner, tid, tok, roles)


def test_a_grant_not_issued_by_this_team_is_denied(world):
    o, owner, store, t, tid, tok = world
    g = sd.issue(store, owner, service_id="researcher", kinds=["collaboration"], ttl_s=60, queue=o.queue, task_id=tid, claim_token=tok)
    with pytest.raises(PermissionError):
        t.admit(g.secret)


def test_conversation_between_roles_replies_and_event_type(world):
    o, _, _, t, tid, _ = world
    x = TeamExchange(t, o.ledger)
    r, a = t.grants["researcher"].secret, t.grants["analyst"].secret
    first = x.send(r, "analyst", "m1", {"evidence": "E1"})
    assert x.receive(a) == [first]
    second = x.send(a, "researcher", "m2", {"request": "exact case"}, first["event_id"])
    assert x.receive(r) == [second]
    x.send(r, "analyst", "m3", {"result": "RETEST_PASS"}, second["event_id"])
    rows = [e for e in o.ledger.read_for_task(tid) if e["payload"].get("kind") == "GUIDED_MESSAGE_V1"]
    assert len(rows) == 3 and {e["event_type"] for e in rows} == {EVENT_TYPE} and all(e["event_type"] != "TOOL_USED" for e in rows)


def test_replay_returns_the_same_event_and_a_changed_body_is_a_conflict(world):
    o, _, _, t, *_ = world
    x = TeamExchange(t, o.ledger, max_messages=1)
    r = t.grants["researcher"].secret
    first = x.send(r, "analyst", "m1", {"x": 1})
    assert x.send(r, "analyst", "m1", {"x": 1}) == first                           # replay is allowed even at the budget limit
    with pytest.raises(ValueError, match="conflict"):
        x.send(r, "analyst", "m1", {"x": 2})
    with pytest.raises(ValueError, match="budget"):
        x.send(r, "analyst", "m2", {})


@pytest.mark.parametrize("args,exc", [
    (("outsider", "m1", {}), PermissionError), (("researcher", "m1", {}), PermissionError),          # unknown role, and sending to oneself
    (("analyst", "bad id!", {}), ValueError), (("analyst", "m1", "text"), ValueError), (("analyst", "m1", {"x": "y" * 9000}), ValueError),
    (("analyst", "m1", {}, "missing"), ValueError),
])
def test_invalid_sends_are_refused_and_write_nothing(world, args, exc):
    o, _, _, t, tid, _ = world
    x = TeamExchange(t, o.ledger)
    with pytest.raises(exc):
        x.send(t.grants["researcher"].secret, *args)
    assert [e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE] == []


def test_a_reply_must_answer_a_message_addressed_to_the_sender(world):
    o, _, _, t, *_ = world
    x = TeamExchange(t, o.ledger)
    r, a = t.grants["researcher"].secret, t.grants["analyst"].secret
    first = x.send(r, "analyst", "m1", {})
    with pytest.raises(ValueError, match="invalid reply"):
        x.send(r, "analyst", "m2", {}, first["event_id"])                           # the researcher cannot reply to their own message
    assert x.send(a, "researcher", "m3", {}, first["event_id"])["payload"]["reply_to"] == first["event_id"]


def test_revoked_destination_or_sender_and_released_claim_deny(world):
    o, owner, store, t, tid, tok = world
    x = TeamExchange(t, o.ledger)
    r, a = t.grants["researcher"].secret, t.grants["analyst"]
    sd.revoke(store, owner, a.delegation_id)
    with pytest.raises(pa.AdmissionDenied):
        x.send(r, "analyst", "m1", {})
    with pytest.raises(pa.AdmissionDenied):
        x.receive(a.secret)
    o.queue.release_claim(tid, tok)
    with pytest.raises(pa.AdmissionDenied):
        x.send(r, "analyst", "m2", {})


def test_close_revokes_every_member(world):
    o, owner, store, t, *_ = world
    secrets = [g.secret for g in t.grants.values()]
    t.close()
    for s in secrets:
        with pytest.raises(pa.AdmissionDenied):
            t.admit(s)


def test_the_budget_is_exact_across_two_exchange_instances_sending_concurrently(world):
    """Two instances have two process-local locks: only the shared ledger section can keep the budget exact."""
    o, _, _, t, tid, _ = world
    x1, x2 = TeamExchange(t, o.ledger, max_messages=4), TeamExchange(t, o.ledger, max_messages=4)
    r = t.grants["researcher"].secret
    outcome = []

    def run(x, base):
        for i in range(4):
            try:
                x.send(r, "analyst", "m%d_%d" % (base, i), {"i": i})
                outcome.append("ok")
            except ValueError:
                outcome.append("budget")
    threads = [threading.Thread(target=run, args=(x1, 1)), threading.Thread(target=run, args=(x2, 2))]
    [th.start() for th in threads]
    [th.join(timeout=120) for th in threads]
    assert outcome.count("ok") == 4 and outcome.count("budget") == 4
    assert len([e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE]) == 4


def test_the_budget_stays_exact_when_a_write_is_slow_only_the_shared_section_serialises_it(world):
    """A real delay between the budget check and the write forces the race: without the shared section both instances read the same row count."""
    o, _, _, t, tid, _ = world
    real = o.ledger.append_once

    def slow(*a, **k):
        time.sleep(0.15)
        return real(*a, **k)
    o.ledger.append_once = slow
    x1, x2 = TeamExchange(t, o.ledger, max_messages=1), TeamExchange(t, o.ledger, max_messages=1)
    r = t.grants["researcher"].secret
    out = []

    def run(x, mid):
        try:
            x.send(r, "analyst", mid, {})
            out.append("ok")
        except ValueError:
            out.append("budget")
    threads = [threading.Thread(target=run, args=(x1, "a")), threading.Thread(target=run, args=(x2, "b"))]
    [th.start() for th in threads]
    [th.join(timeout=120) for th in threads]
    assert sorted(out) == ["budget", "ok"] and len([e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE]) == 1


def test_the_ledger_key_alone_deduplicates_when_the_row_scan_is_stale(world):
    """Second layer: even if a sender's scan missed the first event (another process wrote it), append_once returns the same event."""
    o, _, _, t, tid, _ = world
    x = TeamExchange(t, o.ledger)
    r = t.grants["researcher"].secret
    first = x.send(r, "analyst", "m1", {"v": 1})
    x._rows = lambda: []
    again = x.send(r, "analyst", "m1", {"v": 1})
    assert again["event_id"] == first["event_id"]
    with pytest.raises(ValueError, match="conflict"):
        x.send(r, "analyst", "m1", {"v": 2})
    assert len([e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE]) == 1


def test_a_revocation_between_the_checks_and_the_write_stops_the_write(world):
    o, owner, store, t, tid, _ = world
    x = TeamExchange(t, o.ledger)
    real_rows = x._rows

    def revoke_then_rows():
        sd.revoke(store, owner, t.grants["analyst"].delegation_id)          # the recipient is revoked while the sender is inside the section
        return real_rows()
    x._rows = revoke_then_rows
    with pytest.raises(pa.AdmissionDenied):
        x.send(t.grants["researcher"].secret, "analyst", "m1", {})
    assert [e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE] == []


def test_the_same_message_id_sent_concurrently_leaves_exactly_one_event(world):
    o, _, _, t, tid, _ = world
    x1, x2 = TeamExchange(t, o.ledger), TeamExchange(t, o.ledger)
    r = t.grants["researcher"].secret
    out = []
    threads = [threading.Thread(target=lambda x=x: out.append(x.send(r, "analyst", "same", {"v": 1}))) for x in (x1, x2, x1, x2)]
    [th.start() for th in threads]
    [th.join(timeout=120) for th in threads]
    assert len(out) == 4 and len({e["event_id"] for e in out}) == 1
    assert len([e for e in o.ledger.read_for_task(tid) if e["event_type"] == EVENT_TYPE]) == 1


def test_a_message_is_evidence_never_an_approval_or_an_execution(world):
    o, _, _, t, tid, _ = world
    x = TeamExchange(t, o.ledger)
    x.send(t.grants["researcher"].secret, "analyst", "m1", {"consistency": "PASS", "independent_review": "NOT_ATTESTED"})
    assert o.queue.get(tid)["state"] not in ("COMPLETED",)
    assert not [e for e in o.ledger.read_for_task(tid) if e["event_type"] in ("TOOL_USED", "APPROVAL_GRANTED", "TASK_COMPLETED")]
