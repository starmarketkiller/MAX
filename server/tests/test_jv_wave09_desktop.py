"""Wave 09 candidate window and core pieces. They do not call the live gateway."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jarvis_v1.desk_knowledge.chief import brief
from jarvis_v1.desk_knowledge.events import feed_from_index
from jarvis_v1.desk_knowledge.model import KnowledgeCandidate, present
from jarvis_v1.desk_knowledge.proposals import compile_request
from jarvis_v1.knowledge_pilot import build_index
from jarvis_v1.mobile.feed import today_snapshot

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 14, 14, 10, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture(scope="module")
def index():
    return build_index()


def test_authorized_question_cites_the_index_and_marks_history(index):
    view = KnowledgeCandidate(index).ask("A che punto siamo con Jarvis?")
    assert view["state"] == "HISTORICAL"
    assert view["current"] is False
    assert view["citations"]
    assert view["citations"][0]["sha256"].startswith("86c5ac43")
    assert view["contradiction"]["resolved"] is False
    assert "non è lo stato" in view["limits"].casefold() or view["historical"] is True


def test_five_questions_keep_layers_and_citations(index):
    view = KnowledgeCandidate(index).quick("where")
    assert any(item["state"] == "DEMONSTRATED" for item in view["layers"])
    assert any(item["state"] == "UNKNOWN" for item in view["layers"])
    assert {item["source_id"] for item in view["citations"]} >= {"A", "B", "D"}
    assert view["citations"][0]["version"]


def test_missing_index_unknown_denied_sources_and_stale_label():
    assert KnowledgeCandidate(None).ask("A che punto siamo?")["state"] == "UNKNOWN"
    candidate = KnowledgeCandidate({"facts": [{"id": "x"}], "sources": []})
    assert candidate.ask("Apri il quinto documento")["state"] == "DENIED"
    assert candidate.ask("Leggi il vault")["state"] == "DENIED"
    stale = present({"state": "STALE", "answer": "vecchio", "live": False, "citations": []})
    assert stale["stale"] is True and stale["current"] is False


def test_chat_survives_the_knowledge_page_and_close_writes_nothing(index, monkeypatch, tmp_path):
    sentinel = tmp_path / "history.json"
    sentinel.write_text("untouched", encoding="utf-8")

    def refuse_write(*_args, **_kwargs):
        raise AssertionError("WRITE")

    monkeypatch.setattr(Path, "write_text", refuse_write)
    monkeypatch.setattr(Path, "write_bytes", refuse_write)
    candidate = KnowledgeCandidate(index)
    candidate.note("resta qui")
    candidate.show_knowledge()
    candidate.ask("Quali agenti abbiamo valutato?")
    restored = candidate.show_chat()
    assert restored[0]["text"] == "resta qui"
    assert candidate.close()["history_written"] is False
    monkeypatch.undo()
    assert sentinel.read_text(encoding="utf-8") == "untouched"


def test_chief_feed_and_proposal_share_the_index_without_execution(index):
    report = brief(index)
    assert report["live"] is False
    assert report["completed"] == []
    assert report["blocks"]
    assert {item["id"] for item in report["pending_decisions"]} == {"W08-NO-GATEWAY", "W08-FIFTH-SOURCE"}
    projected = feed_from_index(index, now=NOW)
    assert projected["live_services"] is False
    assert projected["second_ledger"] is False
    assert any(card["event_type"] == "decision" for card in projected["cards"])
    snapshot = today_snapshot(projected)
    assert snapshot["verified_blocked_tasks"] is None
    proposal = compile_request("Prepara un riepilogo delle fonti già autorizzate")
    assert proposal["state"] == "PROPOSED" and proposal["executed"] is False
    assert compile_request("Apri il vault e invia una email")["state"] == "DENIED"


def test_candidate_window_switches_without_replacing_the_client(index):
    pytest.importorskip("tkinter")
    from jarvis_v1.desk_knowledge.window import CandidateWindow
    window = CandidateWindow(KnowledgeCandidate(index))
    window.root.withdraw()
    window.chat_entry.insert("1.0", "messaggio locale")
    window.keep_message()
    window.show_knowledge()
    window.question.insert("1.0", "Puoi leggere il Vault?")
    window.ask()
    shown = window.answer.get("1.0", "end")
    assert "DENIED" in shown or "negato" in shown.casefold()
    window.show_chat()
    assert "messaggio locale" in window.transcript.get("1.0", "end")
    assert window.root.title().startswith("Jarvis candidato")
    window.close()


def test_new_package_does_not_name_the_gateway_port_or_open_urls():
    directory = ROOT / "server" / "jarvis_v1" / "desk_knowledge"
    for path in directory.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "8765" not in text
        assert "urlopen" not in text
        assert "DesktopSession" not in text
        assert "activate_desktop_gateway" not in text
