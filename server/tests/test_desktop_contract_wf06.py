"""WF-06 items 5-6 - desktop capability slot (declared only) and the admission DECISION for an external desktop executor. Nothing here starts a desktop tool."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):      # `core` (the orchestrator package alias) must resolve when this file runs alone
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import desktop_executor_contract as dc  # noqa: E402
from jarvis_v1.principal_admission import AdmissionDenied  # noqa: E402

SHA = "6066e577444ff92e4ec599dcc36925b476e09cd6"


class Principal:
    proof_kind, task_id, proof_id = "TASK_CLAIM", "T1", "P1"

    def __init__(self, fail=None):
        self.fail = fail

    def check(self, *, full=True, now=None):
        if self.fail:
            raise AdmissionDenied(self.fail)


class Admit:
    def __init__(self, deny=None, check_fails=None):
        self.calls, self.deny, self.check_fails = [], deny, check_fails

    def __call__(self, kinds):
        self.calls.append(tuple(kinds))
        if self.deny:
            raise AdmissionDenied(self.deny)
        return Principal(self.check_fails)


def req(**kw):
    base = {"action_class": dc.ACTION_READ, "target": {"process": "notepad.exe", "window_title": "notes"}, "description": "read the notes window"}
    base.update(kw)
    return base


def run(request, admit=None, gate=None):
    return dc.authorize_desktop_action(request, admit=admit or Admit(), effect_gate=gate)


# ---- the decision ------------------------------------------------------------------------------------------------
def test_a_read_of_a_neutral_window_is_admitted_but_never_executed():
    a = Admit()
    out = run(req(), a)
    assert out["allowed"] is True and out["executed"] is False and a.calls == [("desktop_action",)]


@pytest.mark.parametrize("bad", [None, [], "x", 3])
def test_a_request_that_is_not_an_object_is_refused(bad):
    assert run(bad)["reason"] == "DESKTOP_REQUEST_INVALID"


def test_an_unknown_action_class_is_refused():
    assert run(req(action_class="DRAG_EVERYTHING"))["reason"] == "DESKTOP_ACTION_CLASS_UNKNOWN"


@pytest.mark.parametrize("target", [None, {}, {"process": ""}, {"window_title": "front"}, "notepad"])
def test_an_unidentified_target_is_refused(target):
    assert run(req(target=target))["reason"] == "DESKTOP_TARGET_UNIDENTIFIED"


@pytest.mark.parametrize("target", [{"process": "metatester64.exe"}, {"process": "terminal64.exe"}, {"process": "TeamViewer.exe"},
                                    {"process": "notepad.exe", "window_title": "Desktop Commander"}, {"process": "metaeditor64.exe"}])
def test_protected_targets_are_refused_before_any_claim_is_touched(target):
    a = Admit()
    out = run(req(target=target), a)
    assert out["reason"] == "DESKTOP_TARGET_PROTECTED" and a.calls == []


def test_a_broker_effect_in_the_text_is_refused_before_admission():
    a = Admit()
    out = run(req(description="sell gold at market now"), a)
    assert out["reason"].startswith("DESKTOP_BROKER_EFFECT_BLOCKED:") and a.calls == []


def test_a_structured_broker_intent_is_refused_before_admission():
    a = Admit()
    out = run(req(action_intent={"places_order": True}), a)
    assert out["reason"].startswith("DESKTOP_BROKER_EFFECT_BLOCKED:") and a.calls == []


def test_an_admission_denial_is_a_denial_with_its_reason():
    out = run(req(), Admit(deny="CLAIM_LOST"))
    assert out == {"allowed": False, "reason": "ADMISSION_DENIED:CLAIM_LOST", "executed": False}


def test_a_principal_that_fails_its_full_check_is_a_denial():
    assert run(req(), Admit(check_fails="AUTHORIZATION_EXPIRED"))["reason"] == "ADMISSION_DENIED:AUTHORIZATION_EXPIRED"


def test_an_input_action_without_a_gate_is_not_admitted():
    assert run(req(action_class=dc.ACTION_INPUT))["reason"] == "DESKTOP_EFFECT_GATE_REQUIRED"


@pytest.mark.parametrize("gate", [lambda: False, lambda: None, lambda: 1, lambda: "yes"])
def test_an_input_action_needs_the_gate_to_be_exactly_true(gate):
    assert run(req(action_class=dc.ACTION_INPUT), gate=gate)["reason"] == "AUTHORIZATION_LOST_BEFORE_DESKTOP_EFFECT"


def test_a_gate_that_raises_is_closed():
    def boom():
        raise RuntimeError("x")
    assert run(req(action_class=dc.ACTION_INPUT), gate=boom)["reason"] == "AUTHORIZATION_LOST_BEFORE_DESKTOP_EFFECT"


def test_an_input_action_with_an_open_gate_is_admitted_not_executed():
    out = run(req(action_class=dc.ACTION_INPUT), gate=lambda: True)
    assert out["allowed"] is True and out["executed"] is False and out["admission"]["proof_kind"] == "TASK_CLAIM"


def test_a_read_does_not_need_the_effect_gate():
    assert run(req(action_class=dc.ACTION_READ), gate=None)["allowed"] is True


# ---- the manifest: declared, validated, never a grant ----------------------------------------------------------------
def write(tmp_path, rows):
    path = tmp_path / "desktop_capabilities_v1.json"
    path.write_text(json.dumps({"providers": rows}), encoding="utf-8")
    return path


GOOD = {"id": "freefall", "source_repository": "freefall", "source_commit": SHA, "capabilities": ["desktop_screen_read"], "side_effects": ["read"]}


def test_a_missing_manifest_registers_nothing(tmp_path):
    assert dc.load_manifest(tmp_path / "absent.json") == []


def test_an_unreadable_manifest_registers_nothing(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{not json", encoding="utf-8")
    assert dc.load_manifest(p) == []


def test_a_valid_row_is_loaded(tmp_path):
    assert [r["id"] for r in dc.load_manifest(write(tmp_path, [GOOD]))] == ["freefall"]


@pytest.mark.parametrize("patch", [{"source_commit": "abc"}, {"source_commit": "G" * 40}, {"id": "Bad Id"}, {"capabilities": []},
                                   {"capabilities": ["ok", "Not Ok"]}, {"side_effects": "read"}, {"source_repository": ""}])
def test_an_invalid_row_is_skipped_not_repaired(tmp_path, patch):
    assert dc.load_manifest(write(tmp_path, [dict(GOOD, **patch)])) == []


def test_availability_and_authorisation_claims_in_the_manifest_are_dropped(tmp_path):
    row = dc.load_manifest(write(tmp_path, [dict(GOOD, available=True, tested=True, execution_authorized=True, permissions=["all"])]))[0]
    assert set(row) == {"id", "source_repository", "source_commit", "capabilities", "side_effects"}


def test_one_bad_row_does_not_hide_a_good_one(tmp_path):
    rows = dc.load_manifest(write(tmp_path, [dict(GOOD, id="Bad Id"), dict(GOOD, id="parachuting")]))
    assert [r["id"] for r in rows] == ["parachuting"]


# ---- the graph slot ----------------------------------------------------------------------------------------------
def graph(root):
    from jarvis_v1 import capability_graph as cg
    return cg.build_capability_graph(root, agent_document={"payload": {"agents": []}}, agent_source="test")


def test_without_a_manifest_the_graph_has_no_desktop_provider(tmp_path):
    assert not [p for p in graph(tmp_path)["providers"] if p["kind"] == "desktop_executor"]


def test_a_declared_desktop_provider_is_registered_as_declared_only(tmp_path):
    (tmp_path / "contracts").mkdir()
    write(tmp_path / "contracts", [dict(GOOD, available=True, execution_authorized=True)]).rename(tmp_path / "contracts" / "desktop_capabilities_v1.json")
    providers = [p for p in graph(tmp_path)["providers"] if p["kind"] == "desktop_executor"]
    assert len(providers) == 1
    p = providers[0]
    assert p["provider_id"] == "desktop:freefall" and p["execution_authorized"] is False
    assert p["evidence"]["available"] is False and p["evidence"]["tested"] is False and p["evidence"]["blocked"] == "NOT_QUALIFIED"
    assert p["permissions"] == {"tools": [], "file_access": "NONE", "terminal_access": False, "mt5_access": False}
    assert p["declared_availability"] == "DECLARED_ONLY"
