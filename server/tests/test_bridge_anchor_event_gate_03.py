"""Gate 03 / D2: BRIDGE_ANCHOR_COMMITTED. Backward compatibility, idempotency, provenance, anchor/witness/ledger coherence, recovery,
no credentials in logs, refusal of unauthorised events, and the historical ledger is never rewritten."""
import copy
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

from jarvis_v1 import bridge_credentials as bc  # noqa: E402
from jarvis_v1.bridge_credentials import (ANCHOR_EVENT, ANCHOR_TASK, LedgerWitness, ProtectedAnchor, anchor_dedupe_key,  # noqa: E402
                                          anchor_payload_ok)
from orchestrator_v1.core.ledger import EventLedger, NEXUS_EVENT_SCHEMA  # noqa: E402
from orchestrator_v1.nxs_schema_validator import validate  # noqa: E402
from test_bridge_credentials_gate_02 import World  # noqa: E402

CONTRACTS = SERVER.parent / "contracts"


def _good(anchor_id="a" * 64, generation=3, reason="publish"):
    return {"generation": generation, "digest": "d" * 64, "anchor_id": anchor_id, "reason": reason, "by": "",
            "actor": bc.ANCHOR_ACTOR, "dedupe_key": anchor_dedupe_key(anchor_id, generation)}


@pytest.fixture
def w(tmp_path):
    return World(tmp_path).start()


# ------------------------------------------------------------------ schema: additive, backward compatible
def test_the_schema_change_is_purely_additive():
    current = json.loads((CONTRACTS / "nexus-event.schema.json").read_text(encoding="utf-8"))["properties"]["event_type"]["enum"]
    assert ANCHOR_EVENT in current and current.count(ANCHOR_EVENT) == 1
    import subprocess
    old = subprocess.run(["git", "-C", str(SERVER.parent), "show", "244f6520:contracts/nexus-event.schema.json"],
                         capture_output=True, text=True)
    if old.returncode != 0:
        pytest.skip("Gate 02 commit not available in this checkout")
    before = json.loads(old.stdout)["properties"]["event_type"]["enum"]
    # Convergence 02 added TEAM_MESSAGE (additive, appended last, once). Nothing else may differ: nothing removed, nothing reordered.
    later_additions = ["TEAM_MESSAGE"]
    assert [e for e in current if e != ANCHOR_EVENT and e not in later_additions] == before
    assert all(current.count(e) == 1 for e in later_additions) and current[-len(later_additions):] == later_additions


def test_historical_event_types_still_validate_and_the_new_one_validates():
    for kind in ("TOOL_USED", "TASK_CREATED", "AGENCY_COST_ALERT", ANCHOR_EVENT):
        event = {"event_id": "evt_0123456789abcdef", "event_type": kind, "task_id": "T", "timestamp": "2026-12-15T00:00:00+00:00",
                 "tenant_id": "t", "payload": {}}
        assert validate(event, NEXUS_EVENT_SCHEMA) == [], kind
    bad = {"event_id": "evt_0123456789abcdef", "event_type": "BRIDGE_ANCHOR_COMMITED", "task_id": "T",
           "timestamp": "2026-12-15T00:00:00+00:00", "tenant_id": "t", "payload": {}}
    assert validate(bad, NEXUS_EVENT_SCHEMA) != []


# ------------------------------------------------------------------ payload: strict whitelist (also what keeps secrets out)
@pytest.mark.parametrize("mutate", [
    lambda p: p.update(token="x"), lambda p: p.update(note="free text"), lambda p: p.pop("by"), lambda p: p.update(generation=0),
    lambda p: p.update(generation=True), lambda p: p.update(generation="3"), lambda p: p.update(digest="Z" * 64),
    lambda p: p.update(digest="d" * 63), lambda p: p.update(reason="whatever"), lambda p: p.update(actor="someone-else"),
    lambda p: p.update(by="owner@example"), lambda p: p.update(dedupe_key="anchor-1"), lambda p: p.update(anchor_id="b" * 64),
])
def test_a_payload_outside_the_whitelist_is_refused(mutate):
    payload = _good()
    assert anchor_payload_ok(payload, "a" * 64) is True
    broken = copy.deepcopy(payload)
    mutate(broken)
    assert anchor_payload_ok(broken, "a" * 64) is False


def test_the_witness_will_not_write_an_invalid_event(w):
    with pytest.raises(ValueError):
        w.witness.record(2, "not-a-digest")
    with pytest.raises(ValueError):
        w.witness.record(2, "d" * 64, reason="free text")
    assert [e for e in w.ledger.read_all() if e["event_type"] == ANCHOR_EVENT and e["payload"]["generation"] == 2] == []


# ------------------------------------------------------------------ idempotency, provenance, coherence
def test_recording_the_same_generation_twice_leaves_one_event(w):
    before = len([e for e in w.ledger.read_all() if e["event_type"] == ANCHOR_EVENT])
    w.witness.record(7, "e" * 64)
    w.witness.record(7, "e" * 64)
    after = [e for e in w.ledger.read_all() if e["event_type"] == ANCHOR_EVENT]
    assert len(after) == before + 1
    assert after[-1]["payload"]["actor"] == bc.ANCHOR_ACTOR and after[-1]["task_id"] == ANCHOR_TASK


def test_an_event_for_another_anchor_or_with_a_forged_shape_is_ignored_and_counted(w):
    w.ledger.append(ANCHOR_EVENT, ANCHOR_TASK, {k: v for k, v in _good(anchor_id="c" * 64, generation=99).items()
                                               if k not in ("actor", "dedupe_key")}, actor=bc.ANCHOR_ACTOR)
    w.ledger.append(ANCHOR_EVENT, ANCHOR_TASK, {"generation": 100, "digest": "f" * 64}, actor="intruder")
    w.ledger.append("TOOL_USED", ANCHOR_TASK, {"kind": "bridge_anchor", "generation": 101, "digest": "f" * 64}, actor="intruder")
    state = w.witness.latest()
    assert state is not None and state[0] < 99
    assert w.witness.rejected >= 3


def test_a_perfectly_valid_event_of_another_anchor_is_not_this_anchors_witness(w):
    """Gap found by mutation E03: the whitelist alone accepts it; only the anchor_id binding keeps another anchor's generation out."""
    other = "c" * 64
    body = {k: v for k, v in _good(anchor_id=other, generation=99).items() if k not in ("actor", "dedupe_key")}
    w.ledger.append_once(ANCHOR_EVENT, ANCHOR_TASK, body, actor=bc.ANCHOR_ACTOR, dedupe_key=anchor_dedupe_key(other, 99))
    assert w.witness.latest()[0] < 99
    assert w.witness.rejected >= 1


def test_a_witness_cannot_serve_two_anchors(w, tmp_path):
    other_root = tmp_path / "another-root"
    other_root.mkdir()
    with pytest.raises(PermissionError, match="already bound"):
        ProtectedAnchor(tmp_path / "elsewhere" / "anchor.bin", other_root, w.anchor.backend, w.witness)


def test_a_legacy_gate_02_event_is_still_read_but_never_written_again(w):
    legacy = {"kind": "bridge_anchor", "generation": 50, "digest": "9" * 64}
    w.ledger.append_once("TOOL_USED", ANCHOR_TASK, legacy, actor=bc.ANCHOR_ACTOR, dedupe_key="anchor-50")
    assert w.witness.latest() == (50, "9" * 64)
    w.witness.record(51, "8" * 64)
    assert all(e["event_type"] == ANCHOR_EVENT for e in w.ledger.read_all()
               if e["task_id"] == ANCHOR_TASK and e["payload"].get("generation") == 51)


def test_anchor_witness_and_ledger_agree_after_a_normal_publication(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    from jarvis_v1.bridge_admission import admit_checked
    assert admit_checked(w.adm, w.anchor, **w.request("a", key)) is True
    generation, digest = w.anchor._read()
    assert w.witness.latest() == (generation, digest)


# ------------------------------------------------------------------ recovery, logs, history
def test_recovery_after_an_interrupted_publication_is_an_owner_logged_event(w):
    _, key = w.keyring.issue(w.owner, "a", 600)
    from jarvis_v1.bridge_admission import admit_checked, inventory
    real = w.witness.record

    def crash(*a, **k):
        raise OSError("simulated crash between anchor and witness")
    w.witness.record = crash
    with pytest.raises(OSError):
        admit_checked(w.adm, w.anchor, **w.request("a", key))
    w.witness.record = real
    with pytest.raises(PermissionError, match="witness mismatch"):
        w.anchor.expected()
    w.anchor.recover(w.owner, inventory(w.root))
    assert w.anchor.expected() == inventory(w.root)
    events = [e["payload"] for e in w.ledger.read_for_task(ANCHOR_TASK) if e["event_type"] == ANCHOR_EVENT]
    assert events[-1]["reason"] == "recover" and len(events[-1]["by"]) == 64
    assert w.owner.subject not in json.dumps(events)            # an owner digest, never the identity string


def test_no_key_material_ever_reaches_the_ledger(w):
    entry, key = w.keyring.issue(w.owner, "a", 600)
    from jarvis_v1.bridge_admission import admit_checked
    admit_checked(w.adm, w.anchor, **w.request("a", key))
    blob = Path(w.ledger.path).read_bytes()
    assert key.encode() not in blob if isinstance(key, str) else key not in blob


def test_the_existing_ledger_bytes_are_never_rewritten(w):
    path = Path(w.ledger.path)
    before = path.read_bytes()
    w.witness.record(60, "7" * 64)
    after = path.read_bytes()
    assert after.startswith(before) and len(after) > len(before)        # append-only: the historical prefix is byte-identical
