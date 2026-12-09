"""Wave 07 checks. They do not bind port 8765, open the Vault, or grant the 249 paths."""
import json
from pathlib import Path

import pytest

from jarvis_v1.awareness.consciousness import answer_questions
from jarvis_v1.awareness.evidence_link import link_records
from jarvis_v1.awareness.project_bridge import build_pilot
from jarvis_v1.desktop.decision_record import confirm_decision, propose_decision

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = ROOT / "NEXUS_JARVIS_WAVE06" / "SOURCE_ALLOWLIST.json"


def test_shipped_candidates_cannot_become_a_pilot():
    payload = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    assert payload["activation"] == "NOT_GRANTED"
    assert len(payload["entries"]) > 5
    with pytest.raises(PermissionError, match="PILOT_TOO_WIDE"):
        build_pilot(payload["entries"])
    with pytest.raises(PermissionError, match="PILOT_NOT_APPROVED"):
        build_pilot([{"path": "synthetic/report.md", "authorization": "REQUIRED_NOT_GRANTED"}])
    with pytest.raises(PermissionError, match="PATH_REJECTED"):
        build_pilot([{"path": "vault/segreto.md", "authorization": "OWNER_APPROVED"}])


def test_owner_approved_pilot_stays_within_five_paths():
    catalog = build_pilot([
        {"path": "synthetic/stato.md", "authorization": "OWNER_APPROVED", "project": "NEXUS-SYNTH"},
    ])
    assert catalog["activation"] == "GRANTED"
    assert catalog["recursive_grant"] is False
    assert catalog["entries"][0]["authorization"] == "GRANTED"
    assert catalog["entries"][0]["path"] == "synthetic/stato.md"


def test_questions_stay_unknown_without_authorized_facts():
    denied = answer_questions([{"question": "where", "text": "inventato", "state": "REPORTED"}],
                              authorized=False)
    assert denied["answers"]["where"]["state"] == "UNKNOWN"
    assert "inventato" not in json.dumps(denied)
    answered = answer_questions([
        {"question": "priority", "text": "Collaudo della finestra.", "state": "REPORTED",
         "kind": "report", "source": "synthetic/stato.md", "observed_at": "2026-11-13T23:13:00+01:00"},
        {"question": "priority", "text": "Altra priorità.", "state": "FAILED",
         "kind": "proposal", "source": "synthetic/proposta.md", "observed_at": "2026-11-01T00:00:00+01:00"},
    ], authorized=True)
    assert answered["answers"]["priority"]["state"] == "CONTRADICTORY"
    assert answered["answers"]["where"]["state"] == "UNKNOWN"
    assert answered["answers"]["priority"]["facts"][1]["verification"] == "proposal"
    assert answered["live_update"] is False


def test_evidence_links_do_not_create_a_store():
    linked = link_records([
        {"id": "r1", "kind": "report", "ref": "jarvis-status", "state": "REPORTED",
         "observed_at": "2026-11-13T17:40:55+01:00"},
        {"id": "r2", "kind": "report", "ref": "jarvis-status", "state": "FAILED",
         "observed_at": "2026-11-13T01:36:58+01:00"},
    ])
    assert linked["stored"] is False
    assert linked["database"] is None
    assert linked["contradictions"][0]["ids"] == ["r1", "r2"]


def test_decision_memory_does_not_import_documents():
    pending = propose_decision(decision_id="D-07", summary="Non aprire il Vault.",
                               reason="Manca l'autorizzazione.", alternatives=["Aprire tutto"])
    assert pending["written"] is False
    assert pending["imported_documents"] is False
    held = confirm_decision(pending, confirmed=False, approver="owner")
    assert held["written"] is False
    saved = confirm_decision(pending, confirmed=True, approver="owner")
    assert saved["written"] is True
    assert saved["personal_memory"] is False
    assert saved["approved_by"] == "owner"
    poisoned = {**pending, "imported_documents": True}
    refused = confirm_decision(poisoned, confirmed=True, approver="owner")
    assert refused["written"] is False
