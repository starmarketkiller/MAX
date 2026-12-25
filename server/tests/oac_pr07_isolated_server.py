"""Isolated loopback review server. Reuses review_bridge. Fixture credentials are not real VEGETA authentication."""
import hashlib
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def fixture_decode(secret, token):
    try:
        raw, mac = token.split(".", 1)
        expect = hmac.new(secret, raw.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, mac):
            raise ValueError("bad mac")
        return json.loads(raw)
    except Exception as exc:
        raise ValueError("SESSION_INVALID_OR_REVOKED") from exc


def fixture_token(secret, claims):
    raw = json.dumps(claims, separators=(",", ":"), sort_keys=True)
    mac = hmac.new(secret, raw.encode("utf-8"), hashlib.sha256).hexdigest()
    return raw + "." + mac


class ReviewHandler(BaseHTTPRequestHandler):
    secret = b"fixture-only"
    store = None
    csrf = "fixture-csrf"

    def log_message(self, fmt, *args):
        return

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _principal(self):
        from jarvis_v1.minimum import review_bridge
        delegation = self.headers.get("X-Nexus-Delegation")
        if delegation:
            return review_bridge.admit_reviewer(delegation_secret=delegation, store=self.store)
        auth = self.headers.get("Authorization") or ""
        cookie = self.headers.get("Cookie") or ""
        token = None
        from_cookie = False
        if auth.lower().startswith("bearer "):
            token = auth.split(" ", 1)[1].strip()
        elif "nexus_session=" in cookie:
            token = cookie.split("nexus_session=", 1)[1].split(";", 1)[0]
            from_cookie = True
        if not token:
            raise review_bridge.ReviewRefused("REVIEWER_NOT_ADMITTED")
        if from_cookie and self.command != "GET":
            if self.headers.get("X-Nexus-CSRF") != self.csrf:
                raise review_bridge.ReviewRefused("CSRF_TOKEN_INVALID")
        return review_bridge.admit_reviewer(session_token=token, decode=lambda t: fixture_decode(self.secret, t))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_POST(self):
        from jarvis_v1.minimum import review_bridge
        try:
            body = self._body()
            if self.path == "/api/jarvis/minimum/independent-review":
                principal = self._principal()
                result = review_bridge.submit_review(principal, body if isinstance(body, dict) else {})
            elif self.path == "/api/jarvis/minimum/independent-review/consume":
                if not isinstance(body, dict):
                    return self._json(422, {"code": "REVIEW_TARGET_INVALID", "gate": "CLOSED"})
                try:
                    principal = self._principal()
                except review_bridge.ReviewRefused as exc:
                    delegation = self.headers.get("X-Nexus-Delegation")
                    if exc.reason != "TASK_NOT_ACTIVE" or not delegation:
                        raise
                    principal = review_bridge.admit_reviewer(
                        delegation_secret=delegation, store=self.store, historical_completed=True)
                result = review_bridge.consume_review(principal, body.get("mission_id"), body.get("attempt"))
            else:
                return self._json(404, {"code": "NOT_FOUND"})
        except review_bridge.ReviewRefused as exc:
            return self._json(403, {"code": exc.reason, "gate": "CLOSED", "execution_authorized": False})
        except Exception:
            return self._json(403, {"code": "REVIEWER_NOT_ADMITTED", "gate": "CLOSED"})
        if not result.get("accepted"):
            return self._json(403, result)
        return self._json(200, result)

    def do_GET(self):
        from jarvis_v1.minimum import review_bridge
        parsed = urlparse(self.path)
        if parsed.path != "/api/jarvis/minimum/independent-review/f2":
            return self._json(404, {"code": "NOT_FOUND"})
        qs = parse_qs(parsed.query)
        mission_id = (qs.get("mission_id") or [""])[0]
        try:
            attempt = int((qs.get("attempt") or ["0"])[0])
        except ValueError:
            return self._json(422, {"code": "REVIEW_TARGET_INVALID", "gate": "CLOSED"})
        try:
            delegation = self.headers.get("X-Nexus-Delegation")
            auth = self.headers.get("Authorization") or ""
            if delegation:
                principal = review_bridge.admit_f2_reader(delegation_secret=delegation, store=self.store)
            elif auth.lower().startswith("bearer "):
                token = auth.split(" ", 1)[1].strip()
                principal = review_bridge.admit_f2_reader(
                    session_token=token, decode=lambda t: fixture_decode(self.secret, t))
            else:
                raise review_bridge.ReviewRefused("F2_READER_NOT_ADMITTED")
            review_bridge.authorize_f2_reader(principal, mission_id, attempt)
        except review_bridge.ReviewRefused as exc:
            return self._json(403, {"code": exc.reason, "gate": "CLOSED", "execution_authorized": False})
        result = review_bridge.f2_readback(mission_id, attempt)
        result["execution_authorized"] = False
        result["gate"] = "CLOSED"
        return self._json(200 if result.get("accepted") or result.get("reason") else 200, result)


def serve(store, secret=b"fixture-only"):
    ReviewHandler.store = store
    ReviewHandler.secret = secret
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), ReviewHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd
