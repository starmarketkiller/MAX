"""JV-29 mobile companion. Synthetic fixture only. No gateway, archive, or remote access."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import tempfile
import threading
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from jarvis_v1.desktop.decision_record import propose_decision
from jarvis_v1.mobile.api import issue_session, public_log, read_feed, revoke
from jarvis_v1.mobile.feed import project, today_snapshot, visible_cards, widget_preview
from jarvis_v1.mobile.fixture import NOW, demo_feed, raw_events, sources, write_feed
from jarvis_v1.mobile.preview import serve
from jarvis_v1.mobile.schema import parse_event

ROOT = Path(__file__).resolve().parents[2]
PWA = ROOT / "NEXUS_JARVIS_MOBILE_V1" / "pwa"
FEED_PATH = PWA / "synthetic_feed.json"


def _base(**overrides):
    event = {
        "event_id": "evt-one", "schema_version": 1, "event_type": "task", "project_id": "NEXUS",
        "source_id": "reports", "source_version": "fixture-1",
        "occurred_at": "2026-11-13T12:00:00+00:00", "observed_at": "2026-11-13T12:05:00+00:00",
        "title": "Task di prova", "summary": "Solo fixture.", "status": "QUEUED",
        "severity": "normal", "evidence_level": "synthetic", "evidence_ref": "fixture:one",
        "requires_user_action": False, "action_type": "none", "permissions_scope": ["read"],
        "is_stale": False,
    }
    event.update(overrides)
    return event


def test_arrival_time_is_not_an_event_time():
    raw = _base()
    del raw["occurred_at"]
    raw["received_at"] = "2026-11-13T12:06:00+00:00"
    with pytest.raises(ValueError, match="OCCURRED_AT_REQUIRED"):
        parse_event(raw)


def test_write_and_approval_actions_are_rejected():
    with pytest.raises(ValueError, match="SCOPE"):
        parse_event(_base(permissions_scope=["write"]))
    with pytest.raises(ValueError, match="ACTION"):
        parse_event(_base(action_type="approve"))


def test_private_markers_never_enter_a_card():
    with pytest.raises(ValueError, match="TITLE"):
        parse_event(_base(title="porta 8765"))
    with pytest.raises(ValueError, match="EVIDENCE_REF"):
        parse_event(_base(evidence_ref="vault/segreto"))


def test_agent_claim_is_not_verified_completion():
    claim = parse_event(_base(event_type="agent", status="COMPLETED", evidence_level="synthetic"))
    verified = parse_event(_base(status="COMPLETED", evidence_level="real"))
    assert claim["agent_claim_only"] is True
    assert claim["verified_completion"] is False
    assert verified["verified_completion"] is True


def test_priority_and_freshness_order_the_fixture():
    feed = demo_feed()
    assert [card["event_id"] for card in feed["cards"]] == [
        "evt-critical", "evt-decision", "evt-blocked", "evt-done", "evt-agent-claim",
        "evt-stale", "evt-offline", "evt-agent-run", "evt-unknown", "evt-opportunity",
    ]


def test_duplicate_sources_keep_one_stronger_card():
    feed = demo_feed()
    assert len(raw_events()) == 11
    assert len(feed["cards"]) == 10
    critical = feed["cards"][0]
    assert critical["evidence_level"] == "real"
    assert critical["source_ids"] == ["desktop", "reports"]


def test_reconnect_keeps_a_card_missing_from_the_new_batch():
    first = project(raw_events(), sources=sources(), now=NOW)
    again = project([raw_events()[0]], sources=sources(), now=NOW, retained=first["cards"])
    assert "evt-opportunity" in {card["event_id"] for card in again["cards"]}


def test_missing_sources_stay_unknown_instead_of_zero():
    feed = project([], sources={"ledger": {"status": "UNKNOWN"}}, now=NOW)
    snapshot = today_snapshot(feed)
    assert snapshot["nexus_status"] == "UNKNOWN"
    assert snapshot["verified_pending_decisions"] is None
    assert snapshot["verified_blocked_tasks"] is None
    assert snapshot["observed_active_agents"] is None
    assert snapshot["last_verified_at"] is None


def test_old_observation_is_stale_and_not_counted():
    feed = project([
        _base(event_id="evt-old", status="COMPLETED", evidence_level="real",
              occurred_at="2026-11-08T10:00:00+00:00", observed_at="2026-11-08T10:00:00+00:00"),
    ], sources={"reports": {"status": "online"}}, now=NOW)
    assert feed["cards"][0]["display_status"] == "STALE"
    snapshot = today_snapshot(feed)
    assert snapshot["nexus_status"] == "STALE"
    assert snapshot["verified_blocked_tasks"] == 0


def test_offline_source_hides_counts():
    feed = project([_base(source_id="queue")], sources={"queue": {"status": "offline"}}, now=NOW)
    assert feed["cards"][0]["display_status"] == "OFFLINE"
    snapshot = today_snapshot(feed)
    assert snapshot["nexus_status"] == "OFFLINE"
    assert snapshot["verified_pending_decisions"] is None


def test_online_source_can_report_a_real_zero():
    feed = project([
        _base(status="COMPLETED", evidence_level="real"),
    ], sources={"reports": {"status": "online"}}, now=NOW)
    snapshot = today_snapshot(feed)
    assert snapshot["nexus_status"] == "AVAILABLE"
    assert snapshot["verified_pending_decisions"] == 0
    assert snapshot["observed_active_agents"] == 0


def test_synthetic_running_agent_is_not_an_observed_agent():
    feed = project([
        _base(event_id="evt-agent", event_type="agent", status="RUNNING", evidence_level="synthetic"),
    ], sources={"desktop": {"status": "online"}}, now=NOW)
    assert today_snapshot(feed)["observed_active_agents"] == 0


def test_filters_select_the_declared_slices():
    cards = demo_feed()["cards"]
    assert {card["event_type"] for card in cards} == {
        "project_status", "agent", "task", "decision", "notification", "report", "opportunity",
    }
    assert [card["event_id"] for card in visible_cards(cards, feed_filter="decisions")] == ["evt-decision"]
    assert [card["event_id"] for card in visible_cards(cards, waiting=True)] == ["evt-decision"]
    assert "evt-opportunity" not in {card["event_id"] for card in visible_cards(cards, priority=True)}
    unread = visible_cards(cards, unread=True, seen={"evt-critical"})
    assert "evt-critical" not in {card["event_id"] for card in unread}


def test_widget_preview_matches_the_feed_and_is_not_native():
    feed = demo_feed()
    preview = widget_preview(feed)
    assert preview["native_widget"] is False
    assert preview["conversation_href"] is None
    assert [item["event_id"] for item in preview["highlights"]] == [
        card["event_id"] for card in feed["cards"][:3]
    ]
    assert preview["verified_pending_decisions"] == feed["today"]["verified_pending_decisions"]
    assert preview["verified_pending_decisions"] is None


def test_read_api_cannot_approve_or_reach_private_paths():
    feed = demo_feed()
    session = issue_session(NOW)
    header = "Bearer " + session["token"]
    posted = read_feed(feed, session=session, header=header, now=NOW, method="POST", path="/approve")
    assert posted == {"ok": False, "status": 405, "error": "READ_ONLY"}
    for path in ("/approve", "/proxy/8765", "/Vault/file"):
        denied = read_feed(feed, session=session, header=header, now=NOW, path=path)
        assert denied["status"] == 404


def test_session_expires_revokes_and_rejects_a_worker():
    feed = demo_feed()
    session = issue_session(NOW)
    ok = read_feed(feed, session=session, header="Bearer " + session["token"], now=NOW)
    assert ok["status"] == 200 and ok["writes"] is False
    expired = read_feed(feed, session=session, header="Bearer " + session["token"],
                        now=NOW + timedelta(minutes=16))
    assert expired["status"] == 401
    revoked = read_feed(feed, session=revoke(session), header="Bearer " + session["token"], now=NOW)
    assert revoked["status"] == 401
    worker = dict(session, worker=True, subject="worker")
    assert read_feed(feed, session=worker, header="Bearer " + session["token"], now=NOW)["status"] == 401


def test_gateway_token_cannot_become_the_mobile_session(monkeypatch):
    monkeypatch.setenv("NEXUS_BRIDGE_TOKEN", "desktop-gateway-token")
    with pytest.raises(RuntimeError, match="GATEWAY_TOKEN_REUSED"):
        issue_session(NOW, token="desktop-gateway-token")


def test_diagnostic_log_omits_card_text_and_the_session_token():
    feed = demo_feed()
    session = issue_session(NOW)
    result = read_feed(feed, session=session, header="Bearer " + session["token"], now=NOW)
    encoded = json.dumps(result["log"])
    assert session["token"] not in encoded
    assert "title" not in result["log"][0]
    assert "Controllo" not in encoded
    assert public_log(feed["cards"][0]) == {
        "event_id": "evt-critical", "status": "BLOCKED",
        "source_id": "reports", "evidence_level": "real",
    }


def test_loopback_preview_is_read_only(monkeypatch):
    original = socket.socket.connect

    def connect(self, address):
        host = address[0]
        port = address[1]
        assert host == "127.0.0.1"
        assert port != 8765
        return original(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    with tempfile.TemporaryDirectory(prefix="jv-mobile-", dir=ROOT) as directory:
        _assert_loopback_server(Path(directory))
    with pytest.raises(RuntimeError, match="LOOPBACK_ONLY"):
        serve(ROOT, host="0.0.0.0")


def _assert_loopback_server(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>anteprima</title>", encoding="utf-8")
    server = serve(tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        with urlopen(f"http://127.0.0.1:{port}/index.html") as response:
            assert response.status == 200
            assert b"anteprima" in response.read()
        for path, code in (("/index.html?token=secret", 404), ("/8765", 404), ("/vault/file", 404)):
            with pytest.raises(HTTPError) as caught:
                urlopen(f"http://127.0.0.1:{port}{path}")
            assert caught.value.code == code
        with pytest.raises(HTTPError) as posted:
            urlopen(Request(f"http://127.0.0.1:{port}/approve", data=b"{}", method="POST"))
        assert posted.value.code == 405
    finally:
        server.shutdown()
        server.server_close()


def test_shipped_page_is_an_iphone_viewport_without_a_fake_microphone():
    html = (PWA / "index.html").read_text(encoding="utf-8")
    css = (PWA / "app.css").read_text(encoding="utf-8")
    script = (PWA / "app.js").read_text(encoding="utf-8")
    manifest = json.loads((PWA / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert 'name="viewport"' in html and "width=device-width" in html
    assert "viewport-fit=cover" in html
    assert "min-height: 44px" in css
    assert "prefers-reduced-motion" in css
    assert 'id="voice"' in html and "disabled" in html
    assert "Voce non disponibile" in html
    assert "getUserMedia" not in script and "MediaRecorder" not in script
    assert "widgets" not in manifest
    assert "WidgetKit" not in html
    for name in ("index.html", "app.css", "app.js", "manifest.webmanifest", "synthetic_feed.json"):
        text = (PWA / name).read_text(encoding="utf-8").casefold()
        assert "8765" not in text
        assert "vault" not in text
        assert "bearer " not in text


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.disabled = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"])
        if tag == "button" and "disabled" in values:
            self.disabled.append(values.get("id"))


def test_static_page_has_the_feed_regions_and_a_disabled_voice_control():
    parser = _Tags()
    parser.feed((PWA / "index.html").read_text(encoding="utf-8"))
    for region in ("oggi", "priorita", "timeline", "anteprima", "parla", "voice"):
        assert region in parser.ids
    assert "voice" in parser.disabled


def test_shipped_fixture_matches_the_engine():
    write_feed(FEED_PATH)
    shipped = json.loads(FEED_PATH.read_text(encoding="utf-8"))
    assert shipped == demo_feed()
    assert shipped["synthetic"] is True
    assert shipped["live_services"] is False
    assert shipped["today"]["nexus_status"] == "OFFLINE"


def test_browser_filters_follow_the_same_rules():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node non è installato: il filtro è verificato dal motore Python.")
    feed = demo_feed()
    expected = {
        "tasks": [card["event_id"] for card in visible_cards(feed["cards"], feed_filter="tasks")],
        "priority": [card["event_id"] for card in visible_cards(feed["cards"], priority=True)],
    }
    script = """
const mobile = require(process.argv[1]);
const feed = require(process.argv[2]);
const tasks = mobile.visibleCards(feed.cards, {filter: "tasks", seen: new Set()}).map((card) => card.event_id);
const priority = mobile.visibleCards(feed.cards, {filter: "all", priority: true, seen: new Set()}).map((card) => card.event_id);
process.stdout.write(JSON.stringify({tasks, priority}));
"""
    completed = subprocess.run(
        [node, "-e", script, str(PWA / "app.js"), str(FEED_PATH)],
        check=True, capture_output=True, text=True,
    )
    assert json.loads(completed.stdout) == expected


def test_desktop_decision_path_still_does_not_write():
    proposal = propose_decision(decision_id="mobile-check", summary="sintetica", reason="regressione")
    assert proposal["written"] is False
    assert proposal["verification"] == "PENDING"
