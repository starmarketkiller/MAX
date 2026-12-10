"""F12 (VEGETA 24fbb850e7): copertura SOSTITUTIVA per i due xfail di test_free_coding_worker_v1.py (righe 245 e 254).

Gli xfail restano documentati (SUPERSEDED_CONTRACT: il routing Tier 0 di 16dee7eb non e' piu' il contratto). Qui si prova il contratto ATTUALE
dell'azione `conversational_programming` nel percorso operativo (proposta -> approvazione vincolata -> applicazione), in particolare:
  * RIFIUTO esplicito: nessuna scrittura, nessuna ricevuta, e un'approvazione tardiva non puo' resuscitare la proposta;
  * APPROVAZIONE: applica solo la proposta vincolata e solo una volta (copertura gia' in test_approval_continuation_v1, qui il confine col rifiuto);
  * ROUTING: l'azione non e' piu' deterministica (Tier 0) e non scrive senza un'approvazione vincolata;
  * FAIL-CLOSED: senza approvazione una proposta resta in WAITING_APPROVAL e il progetto e' invariato.
Riusa le fixture di test_approval_continuation_v1 (nessun modello, nessuna rete)."""
import pytest

import test_approval_continuation_v1 as base
from jarvis_v1.free_coding_worker import file_digest


def _setup(tmp_path, monkeypatch, task_id):
    service, handler, project = base._service(tmp_path, monkeypatch)
    before = (project / base.SOURCE).read_bytes()
    patch = base._patch(base.FIXED, before)
    base._plant(service, task_id, patch)
    return service, project, before, patch


def _untouched(service, project, before, task_id):
    assert (project / base.SOURCE).read_bytes() == before
    assert base._events(service, task_id, "FILE_CHANGED") == []
    assert "application_receipt" not in service.queue.get(task_id)


def test_explicit_rejection_writes_nothing_and_never_completes(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_REJ")
    response = base._approve(service, "TASK_REJ", patch, approval_action="REJECT")
    record = service.queue.get("TASK_REJ")
    assert response["status"] != "COMPLETED"
    assert record["state"] != "COMPLETED"
    _untouched(service, project, before, "TASK_REJ")


def test_approval_after_rejection_does_not_apply_the_rejected_proposal(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_REJ2")
    base._approve(service, "TASK_REJ2", patch, approval_action="REJECT")
    state_after_reject = service.queue.get("TASK_REJ2")["state"]
    late = base._approve(service, "TASK_REJ2", patch)                      # approvazione correttamente vincolata, ma DOPO il rifiuto
    assert state_after_reject != "WAITING_APPROVAL"                        # il rifiuto ha chiuso l'attesa: non e' piu' approvabile
    assert late["status"] != "COMPLETED" or late.get("response_type") == "ERROR"
    assert service.queue.get("TASK_REJ2")["state"] != "COMPLETED"
    _untouched(service, project, before, "TASK_REJ2")


def test_rejection_does_not_disturb_an_unrelated_waiting_proposal(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_A")
    base._plant(service, "TASK_B", patch)
    base._approve(service, "TASK_A", patch, approval_action="REJECT")
    assert service.queue.get("TASK_B")["state"] == "WAITING_APPROVAL"
    _untouched(service, project, before, "TASK_B")


def test_approval_applies_exactly_the_bound_proposal_once(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_OK")
    first = base._approve(service, "TASK_OK", patch)
    applied = (project / base.SOURCE).read_bytes()
    second = base._approve(service, "TASK_OK", patch)
    assert first["status"] == "COMPLETED" and second["status"] == "COMPLETED"
    assert applied == base.FIXED.encode("utf-8") and file_digest(applied) == patch["proposal_sha256"]
    assert len(base._events(service, "TASK_OK", "FILE_CHANGED")) == 1        # la ripetizione non scrive una seconda volta
    assert service.queue.get("TASK_OK")["application_receipt"]["proposal_sha256"] == patch["proposal_sha256"]


def test_rejection_and_approval_are_different_outcomes_on_identical_proposals(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_X")
    base._plant(service, "TASK_Y", patch)
    base._approve(service, "TASK_X", patch, approval_action="REJECT")
    base._approve(service, "TASK_Y", patch)
    assert service.queue.get("TASK_X")["state"] != "COMPLETED"
    assert service.queue.get("TASK_Y")["state"] == "COMPLETED"
    assert base._events(service, "TASK_X", "FILE_CHANGED") == []


def test_proposal_without_any_decision_stays_waiting_and_project_unchanged(tmp_path, monkeypatch):
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_WAIT2")
    assert service.queue.get("TASK_WAIT2")["state"] == "WAITING_APPROVAL"
    _untouched(service, project, before, "TASK_WAIT2")


def test_conversational_programming_is_not_routed_to_the_deterministic_tier():
    """Contratto attuale (sostituisce l'xfail di riga 245): l'azione non e' piu' Tier 0 deterministico, quindi non puo' scrivere senza approvazione."""
    from core.router import route
    decision = route({"manifest": base._manifest("T5"), "action": "conversational_programming"})
    assert decision.tier != "TIER0_DETERMINISTIC"


def test_unbound_or_wrong_scope_approval_is_refused_and_writes_nothing(tmp_path, monkeypatch):
    """Rifiuto implicito: un'approvazione non vincolata alla proposta (digest sbagliato) e' respinta come un rifiuto, senza effetti."""
    service, project, before, patch = _setup(tmp_path, monkeypatch, "TASK_BADBIND")
    bad = base._approve(service, "TASK_BADBIND", patch, proposal_sha256="0" * 64)
    assert bad["status"] != "COMPLETED"
    assert service.queue.get("TASK_BADBIND")["state"] == "WAITING_APPROVAL"
    _untouched(service, project, before, "TASK_BADBIND")
