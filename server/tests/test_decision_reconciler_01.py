"""Blocco C: continuity after a sudden stop between the TaskQueue write and the Event Ledger write. Real processes, synthetic data."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # first: puts the `core` package on sys.path
from core.decision_reconciler import reconcile
from core.ledger import EventLedger
from core.task_queue import TaskQueue
from jarvis_v1 import research_review as rr
from test_research_review_01 import make_world, package_of, events, session

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
PATHS = [SERVER_DIR, os.path.join(SERVER_DIR, "orchestrator_v1"), TESTS_DIR]


def child(code, *args, timeout=120):
    return subprocess.run([sys.executable, "-c", code, json.dumps(PATHS), *map(str, args)],
                          capture_output=True, text=True, timeout=timeout)


def ledger_lines(svc):
    return Path(svc.ledger.path).read_text(encoding="utf-8").count("\n") if os.path.exists(svc.ledger.path) else 0


def wipe_ledger(svc):
    if os.path.exists(svc.ledger.path):
        os.remove(svc.ledger.path)


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path)


# ---- append_once -------------------------------------------------------------------------------------------------
def test_append_once_deduplicates_by_key_and_keeps_distinct_keys(tmp_path):
    ledger = EventLedger(str(tmp_path / "l.jsonl"))
    a, created_a = ledger.append_once("APPROVAL_REQUIRED", "T", {"x": 1}, dedupe_key="k1")
    b, created_b = ledger.append_once("APPROVAL_REQUIRED", "T", {"x": 2}, dedupe_key="k1")
    c, created_c = ledger.append_once("APPROVAL_REQUIRED", "T", {"x": 3}, dedupe_key="k2")
    d, created_d = ledger.append_once("APPROVAL_GRANTED", "T", {"x": 4}, dedupe_key="k1")
    assert (created_a, created_b, created_c, created_d) == (True, False, True, True)
    assert b["event_id"] == a["event_id"] and len(ledger.read_all()) == 3
    assert a["payload"]["dedupe_key"] == "k1" and a["payload"]["x"] == 1


@pytest.mark.parametrize("bad", [None, "", 5])
def test_append_once_requires_a_key(tmp_path, bad):
    with pytest.raises(ValueError):
        EventLedger(str(tmp_path / "l.jsonl")).append_once("APPROVAL_REQUIRED", "T", {}, dedupe_key=bad)


def test_append_once_honours_a_legacy_match(tmp_path):
    ledger = EventLedger(str(tmp_path / "l.jsonl"))
    ledger.append("APPROVAL_GRANTED", "T", {"resulting_state": "PROPOSAL_ACCEPTED"})
    _event, created = ledger.append_once("APPROVAL_GRANTED", "T", {}, dedupe_key="new",
                                         legacy_match=lambda e: e["payload"].get("resulting_state") == "PROPOSAL_ACCEPTED")
    assert created is False and len(ledger.read_all()) == 1


# ---- reconcile: repair and idempotence ---------------------------------------------------------------------------
def test_dry_run_reports_missing_events_and_writes_nothing(world):
    svc, task = world
    wipe_ledger(svc)
    report = svc.reconcile_proposal_events(apply=False)
    assert report["applied"] is False and [m["event_type"] for m in report["missing"]] == ["APPROVAL_REQUIRED"]
    assert not os.path.exists(svc.ledger.path)


def test_missing_creation_event_is_appended_exactly_once(world):
    svc, task = world
    wipe_ledger(svc)
    first = svc.reconcile_proposal_events()
    second = svc.reconcile_proposal_events()
    assert [a["event_type"] for a in first["appended"]] == ["APPROVAL_REQUIRED"] and second["appended"] == []
    ev = events(svc, task, "APPROVAL_REQUIRED")
    assert len(ev) == 1 and ev[0]["payload"]["reconciled"] is True and ev[0]["payload"]["execution_authorized"] is False
    assert ev[0]["payload"]["source_sha256"] == svc.queue.get(task)["action_params"]["source_sha256"]


def test_missing_decision_event_is_appended_exactly_once(world):
    svc, task = world
    svc.queue.decide_accept_only(task, "APPROVE")            # durable decision, event never written
    assert not events(svc, task, "APPROVAL_GRANTED")
    first = svc.reconcile_proposal_events()
    second = svc.reconcile_proposal_events()
    assert [a["event_type"] for a in first["appended"]] == ["APPROVAL_GRANTED"] and second["appended"] == []
    ev = events(svc, task, "APPROVAL_GRANTED")
    assert len(ev) == 1 and ev[0]["payload"]["resulting_state"] == "PROPOSAL_ACCEPTED"


def test_a_rejected_decision_gets_a_rejection_event(world):
    svc, task = world
    svc.queue.decide_accept_only(task, "REJECT")
    svc.reconcile_proposal_events()
    assert len(events(svc, task, "APPROVAL_REJECTED")) == 1 and not events(svc, task, "APPROVAL_GRANTED")


def test_events_written_before_the_key_existed_are_recognised(world):
    svc, task = world
    svc.queue.decide_accept_only(task, "APPROVE")
    svc.ledger.append("APPROVAL_GRANTED", task, {"message_id": "m", "approval_effect": "ACCEPT_ONLY",
                                                 "resulting_state": "PROPOSAL_ACCEPTED"}, actor="jarvis_gateway")
    report = svc.reconcile_proposal_events()
    assert report["appended"] == [] and len(events(svc, task, "APPROVAL_GRANTED")) == 1
    assert len(events(svc, task, "APPROVAL_REQUIRED")) == 1       # the creation event from finalize is also legacy-compatible


def test_a_bound_decision_event_carries_the_receipt_and_is_not_duplicated_by_reconcile(world):
    svc, task = world
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    svc.apply_research_review(task, receipt)
    assert svc.reconcile_proposal_events()["appended"] == []
    ev = events(svc, task, "APPROVAL_GRANTED")
    assert len(ev) == 1 and ev[0]["payload"]["receipt_digest"] == receipt["receipt_digest"]


def test_reconcile_never_modifies_the_queue(world):
    svc, task = world
    svc.queue.decide_accept_only(task, "APPROVE")
    wipe_ledger(svc)
    before = Path(svc.queue.path).read_bytes()
    svc.reconcile_proposal_events()
    assert Path(svc.queue.path).read_bytes() == before


# ---- altered results ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tamper", ["quote", "source_digest", "execution_flag", "seal"])
def test_a_tampered_record_gets_no_event_and_is_reported(world, tamper):
    svc, task = world
    wipe_ledger(svc)
    data = svc.queue._load()
    params = data[task]["action_params"]
    if tamper == "quote":
        params["extraction"]["selections"][0]["quote"] = "invented"
    elif tamper == "source_digest":
        params["source_sha256"] = "0" * 64
    elif tamper == "execution_flag":
        params["execution_authorized"] = True
    else:
        data[task]["proposal_seal"]["request_fingerprint"] = "f" * 64
    svc.queue._save(data)
    report = svc.reconcile_proposal_events()
    assert report["tampered"] == [task] and report["appended"] == [] and not os.path.exists(svc.ledger.path)


def test_duplicates_are_reported_and_never_removed(world):
    svc, task = world
    dup = {"approval_effect": "ACCEPT_ONLY", "resulting_state": "PROPOSAL_ACCEPTED"}
    svc.queue.decide_accept_only(task, "APPROVE")
    svc.ledger.append("APPROVAL_GRANTED", task, dup)
    svc.ledger.append("APPROVAL_GRANTED", task, dup)
    before = ledger_lines(svc)
    report = svc.reconcile_proposal_events()
    assert any(d["event_type"] == "APPROVAL_GRANTED" and d["count"] == 2 for d in report["duplicates"])
    assert ledger_lines(svc) == before


# ---- real process stops ------------------------------------------------------------------------------------------
STOP_AFTER_FINALIZE = r'''
import json, os, sys
sys.path[:0] = json.loads(sys.argv[1])
from test_research_review_01 import make_world
def hook(svc):
    svc.ledger.append_once = lambda *a, **k: os._exit(17)
make_world(sys.argv[2], before_finalize=hook)
os._exit(0)
'''

STOP_AFTER_DECISION = r'''
import json, os, sys
sys.path[:0] = json.loads(sys.argv[1])
from pathlib import Path
from test_research_review_01 import make_world, package_of
from jarvis_v1 import research_review as rr
svc, task = make_world(sys.argv[2])
receipt = rr.synthetic_review(svc, package_of(svc, task))
Path(sys.argv[2], "receipt.json").write_text(json.dumps(receipt))
svc.ledger.append_once = lambda *a, **k: os._exit(18)
svc.apply_research_review(task, receipt)
os._exit(0)
'''


def test_sudden_stop_after_finalization_then_restart(tmp_path):
    done = child(STOP_AFTER_FINALIZE, tmp_path)
    assert done.returncode == 17, done.stderr[-500:]
    svc = JarvisService(str(tmp_path / "q.json"), str(tmp_path / "l.jsonl"))          # restart
    task = "TASK_RESEARCH_REVIEW"
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"                          # the window is real
    assert not events(svc, task, "APPROVAL_REQUIRED")
    assert svc.reconcile_proposal_events()["appended"][0]["event_type"] == "APPROVAL_REQUIRED"
    assert svc.reconcile_proposal_events()["appended"] == [] and len(events(svc, task, "APPROVAL_REQUIRED")) == 1


def test_sudden_stop_after_the_bound_decision_then_restart(tmp_path):
    done = child(STOP_AFTER_DECISION, tmp_path)
    assert done.returncode == 18, done.stderr[-500:]
    svc = JarvisService(str(tmp_path / "q.json"), str(tmp_path / "l.jsonl"))
    task = "TASK_RESEARCH_REVIEW"
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    rec = svc.queue.get(task)
    assert rec["state"] == "PROPOSAL_ACCEPTED" and rec["review_receipt"]["receipt_digest"] == receipt["receipt_digest"]
    assert not events(svc, task, "APPROVAL_GRANTED")                                   # decision durable, event missing
    report = svc.reconcile_proposal_events()
    assert [a["event_type"] for a in report["appended"]] == ["APPROVAL_GRANTED"]
    assert svc.apply_research_review(task, receipt)["changed"] is False                # a retry changes nothing
    ev = events(svc, task, "APPROVAL_GRANTED")
    assert len(ev) == 1 and ev[0]["payload"]["receipt_digest"] == receipt["receipt_digest"]
    assert svc.queue.get(task)["review_receipt"] == rec["review_receipt"]       # the retry rewrote nothing


RECONCILE_WORKER = r'''
import json, os, sys, time
sys.path[:0] = json.loads(sys.argv[1])
from core.ledger import EventLedger
from core.task_queue import TaskQueue
from core.decision_reconciler import reconcile
queue, ledger, gate = sys.argv[2], sys.argv[3], sys.argv[4]
q, l = TaskQueue(queue), EventLedger(ledger)
deadline = time.time() + 20
while not os.path.exists(gate) and time.time() < deadline:
    time.sleep(0.005)
r = reconcile(q, l)
print(json.dumps({"appended": len(r["appended"]), "tampered": r["tampered"]}))
'''


def test_cooperating_processes_leave_exactly_one_event_each(world, tmp_path):
    svc, task = world
    svc.queue.decide_accept_only(task, "APPROVE")
    wipe_ledger(svc)
    gate = tmp_path / "gate"
    procs = [subprocess.Popen([sys.executable, "-c", RECONCILE_WORKER, json.dumps(PATHS), svc.queue.path, svc.ledger.path, str(gate)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
    time.sleep(1.0)
    gate.write_text("go")
    outs = [p.communicate(timeout=120) for p in procs]
    assert all(p.returncode == 0 for p in procs), [o[1][-300:] for o in outs]
    appended = sum(json.loads(o[0].strip().splitlines()[-1])["appended"] for o in outs)
    assert appended == 2, outs                                  # one APPROVAL_REQUIRED + one APPROVAL_GRANTED across all workers
    assert len(events(svc, task, "APPROVAL_REQUIRED")) == 1 and len(events(svc, task, "APPROVAL_GRANTED")) == 1


def test_a_creation_event_written_before_the_key_existed_is_recognised(world):
    svc, task = world
    wipe_ledger(svc)
    sha = svc.queue.get(task)["action_params"]["source_sha256"]
    svc.ledger.append("APPROVAL_REQUIRED", task, {"approval_effect": "ACCEPT_ONLY", "source_sha256": sha,
                                                  "execution_authorized": False})
    report = svc.reconcile_proposal_events()
    assert report["appended"] == [] and len(events(svc, task, "APPROVAL_REQUIRED")) == 1
