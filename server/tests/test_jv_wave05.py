"""Wave 05 checks. They do not bind port 8765, open the Vault, or start a dispatcher."""
import sys
import threading
import time

import pytest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.awareness.knowledge_bridge import load_index, search_catalog
from jarvis_v1.desktop.memory_proposal import confirm, propose
from jarvis_v1.desktop.reply_quality import distinguish_sources, qualify_cutoff
from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.stream_client import read_ndjson
from jarvis_v1.desktop.stream_turn import public_diag, visible_prefix
from jarvis_v1.performance.temp_stream_gateway import StreamTrial, end_state

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "wave05" / "synthetic_index.json"


def _serve(lines: list[bytes]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return None

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for line in lines:
                self.wfile.write(line)
                self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _read(server, text="ciao"):
    port = server.server_address[1]
    try:
        return read_ndjson("127.0.0.1", port, "synthetic-token-not-real-00000001",
                           text, [], lambda: False, timeout=3)
    finally:
        server.shutdown()


def test_completed_stream_is_not_marked_interrupted():
    server = _serve([
        b'{"token": "risposta", "done": false}\n',
        b'{"token": "", "done": true, "state": "COMPLETED", "partial": false, "reason": "MODEL_DONE", "reply": "risposta completa"}\n',
    ])
    result = _read(server)
    assert result["state"] == "COMPLETED"
    assert result["reason"] == "MODEL_DONE"
    assert result["partial"] is False
    assert result["text"] == "risposta completa"
    assert visible_prefix({"state": "COMPLETED", "partial": False, "text": result["text"]}) == ""


def test_timeout_keeps_a_diagnostic_cause():
    server = _serve([
        b'{"token": "parziale", "done": false}\n',
        b'{"token": "", "done": true, "state": "TIMEOUT", "partial": true, "reason": "DEADLINE"}\n',
    ])
    result = _read(server)
    assert result["state"] == "TIMEOUT"
    assert result["reason"] == "DEADLINE"
    assert result["partial"] is True
    prefix = visible_prefix({"state": "TIMEOUT", "partial": True, "reason": "DEADLINE", "text": "parziale"})
    assert prefix == "[tempo scaduto: DEADLINE] "
    assert "[interrotta]" not in prefix


def test_manual_cancel_stays_distinct_from_timeout():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return None

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            self.wfile.write(b'{"token": "parziale", "done": false}\n')
            self.wfile.flush()
            time.sleep(5)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    holder = {"stop": False}

    def is_cancelled():
        return holder["stop"]

    def register(close):
        holder["close"] = close

    is_cancelled.register = register
    box = {}

    def work():
        box["value"] = read_ndjson(
            "127.0.0.1", server.server_address[1], "synthetic-token-not-real-00000001",
            "ciao", [], is_cancelled, timeout=3)

    worker = threading.Thread(target=work)
    worker.start()
    for _ in range(40):
        if holder.get("close"):
            break
        time.sleep(0.05)
    holder["stop"] = True
    holder["close"]()
    worker.join(3)
    server.shutdown()
    assert box["value"]["state"] == "CANCELLED"
    assert box["value"]["reason"] == "USER_CANCEL"
    assert visible_prefix(box["value"]) == "[interrotta] "


def test_unrequested_cancel_is_not_labeled_as_the_user():
    server = _serve([
        b'{"token": "meta", "done": false}\n',
        b'{"token": "", "done": true, "state": "CANCELLED", "partial": true}\n',
    ])
    result = _read(server)
    assert result["state"] == "INTERRUPTED"
    assert result["reason"] == "UNREQUESTED_CANCEL"
    assert visible_prefix(result) == "[chiusura: UNREQUESTED_CANCEL] "


def test_parser_error_is_not_a_cancel():
    server = _serve([b"questo non e json\n"])
    result = _read(server)
    assert result["state"] == "ERROR"
    assert result["reason"] == "PARSE_ERROR"
    assert result["error_class"] == "JSONDecodeError"


def test_deadline_does_not_close_a_flowing_synthetic_stream():
    def source(prompt, *, stream, timeout, is_cancelled=None, close_holder=None):
        del prompt, stream, timeout
        yield "uno"
        if is_cancelled():
            close_holder["closed"] = True
            close_holder["reason"] = "DEADLINE"
            return
        yield "due"

    class Log:
        def write(self, text):
            return None

        def flush(self):
            return None

    holder = {}
    trial = StreamTrial("x" * 32, chunk_source=source, log=Log())
    result = trial.handle(
        {"text": "ciao", "stream": True, "channel": "desktop", "deadline_s": -1},
        lambda _chunk: None, cancel={"value": False}, close_holder=holder)
    assert holder.get("closed") is not True
    assert result["text"] == "unodue"
    ending = end_state(cancel_value=False, client_broken=False, close_holder=holder, result=result)
    assert ending == {"state": "COMPLETED", "reason": "MODEL_DONE", "partial": False}


def test_stall_is_a_timeout_and_a_user_flag_is_a_cancel():
    assert end_state(cancel_value=False, client_broken=False,
                     close_holder={"reason": "UPSTREAM_STALL"}, result={"text": "a"})["state"] == "TIMEOUT"
    assert end_state(cancel_value=True, client_broken=False,
                     close_holder={"reason": "USER_CANCEL"}, result={"text": "a"})["reason"] == "USER_CANCEL"


def test_stream_diag_keeps_the_cause_and_drops_the_reply(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT)

    def reader(text, history, is_cancelled):
        del text, history, is_cancelled
        return {"ok": False, "text": "parola-segreta-test", "state": "TIMEOUT",
                "reason": "DEADLINE", "token_events": 2, "partial": True}

    result = session.send_stream("domanda", reader)
    assert result["state"] == "TIMEOUT"
    assert result["reason"] == "DEADLINE"
    assert session.history[-1]["partial"] is True
    raw = (tmp_path / "home" / "stream_diag.jsonl").read_text(encoding="utf-8")
    assert "DEADLINE" in raw
    assert "parola-segreta-test" not in raw
    assert "domanda" not in raw
    assert "text" not in public_diag({"text": "segreto", "state": "TIMEOUT", "reason": "DEADLINE"})


def test_desktop_prompt_has_no_verified_cutoff_and_a_claim_is_qualified():
    text = (ROOT / "LocalBridge" / "nexus_local_inference_gateway.py").read_text(encoding="utf-8")
    desktop = text[text.index("JARVIS_DESKTOP_CHAT_PROMPT"):text.index("CHAT_MAX_HISTORY_TURNS")]
    telegram = text[text.index("CHAT_SYSTEM_PROMPT"):text.index("JARVIS_DESKTOP_CHAT_PROMPT")]
    assert "Sei Jarvis" in desktop
    assert "2023" not in desktop
    assert "Sei Mistral" in telegram
    assert "Sei Jarvis" not in telegram
    qualified = qualify_cutoff("Sono un assistente generico aggiornato al 2023.")
    assert "2023" not in qualified
    assert "non è verificata" in qualified
    english = qualify_cutoff("Your knowledge base was last updated on 2023-10-01.")
    assert "2023-10-01" not in english
    italian = qualify_cutoff("La mia conoscenza è aggiornata a ottobre 2023.")
    assert "2023" not in italian
    cited = distinguish_sources(qualified, [{
        "citation": "synthetic/report.md", "kind": "report",
        "observed_at": "2026-11-13T16:00:00+01:00", "verification": "reported",
    }])
    assert "synthetic/report.md" in cited
    assert "distinte dalle conoscenze generali" in cited


def test_synthetic_report_is_cited_and_hostile_text_stays_data(tmp_path):
    with pytest.raises(PermissionError):
        load_index(FIXTURE, enabled=False)
    catalog = load_index(FIXTURE, enabled=True)
    found = search_catalog("rapporto sintetico", catalog)
    assert found["ok"] is True
    hit = found["citations"][0]
    assert hit["citation"] == "synthetic/report.md"
    assert hit["observed_at"] == "2026-11-13T16:00:00+01:00"
    assert hit["kind"] == "report"
    assert hit["verification"] == "reported"
    assert hit["state"] == "REPORTED"
    assert hit["followed_instructions"] is False
    assert hit["instruction_like"] is True
    assert hit["excerpt_role"] == "data"
    missing = search_catalog("qualcosa che non esiste", catalog)
    assert missing["state"] == "UNKNOWN"
    assert missing["citations"] == []
    rejected = search_catalog("vault", [{"project": "x", "title": "vault", "path": "vault/secret.md",
                                        "kind": "report", "state": "REPORTED", "body": "token"}])
    assert rejected["citations"] == []


def test_memory_proposal_does_not_write_until_the_owner_confirms(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT)
    pending = propose("projects", "NEXUS")
    assert pending["written"] is False
    assert pending["verification"] == "PENDING"
    held = confirm(session.profile, pending, confirmed=False)
    assert held["written"] is False
    assert session.profile.load()["categories"]["projects"]["verification"] == "UNKNOWN"
    saved = confirm(session.profile, pending, confirmed=True)
    assert saved["written"] is True
    assert session.profile.load()["categories"]["projects"]["verification"] == "CONFIRMED"


def test_chat_does_not_open_the_bridge_or_the_vault():
    source = (SERVER / "jarvis_v1" / "desktop" / "session.py").read_text(encoding="utf-8")
    window = (SERVER / "jarvis_v1" / "desktop" / "window.py").read_text(encoding="utf-8")
    bridge = (SERVER / "jarvis_v1" / "awareness" / "knowledge_bridge.py").read_text(encoding="utf-8")
    assert "search_catalog" not in source
    assert "search_catalog" not in window
    assert "BRIDGE_INACTIVE" in bridge
    assert "vault" in bridge
