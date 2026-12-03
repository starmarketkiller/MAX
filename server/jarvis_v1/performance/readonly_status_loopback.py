"""Loopback read of one structured status receipt.

This is not a second orchestrator and it does not start the chat gateway.
GET /v1/jarvis/status is the only route. The bearer accepted here is not a
chat or mission permission. Nothing is written unless the caller passes a
ledger path for a test perimeter.
"""
from __future__ import annotations

import hmac
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jsonschema

from jarvis_v1.awareness.export_status import status_export
from jarvis_v1.awareness.grant import ReadGrant
from jarvis_v1.awareness.readonly_projection import build_receipt, denied_receipt
from jarvis_v1.awareness.skills import get_nexus_status

_ROOT = Path(__file__).resolve().parents[3]
_EXPORT_SCHEMA = json.loads((_ROOT / "NEXUS_JV07_LOCAL_CHAT" / "JARVIS_STATUS_EXPORT_V1.schema.json").read_text(encoding="utf-8"))
_RECEIPT_SCHEMA = json.loads((_ROOT / "NEXUS_JV07_LOCAL_CHAT" / "JARVIS_STATUS_READ_RECEIPT_V1.schema.json").read_text(encoding="utf-8"))
_PATH = "/v1/jarvis/status"
_MAX_BYTES = 8192
_HTTP = {
    "OK": 200,
    "DEGRADED": 200,
    "AUTHORIZATION_DENIED": 401,
    "GRANT_REVOKED": 403,
    "GRANT_EXPIRED": 403,
    "GRANT_EXPIRY_REQUIRED": 403,
    "SCOPE_REJECTED": 403,
    "MALFORMED": 400,
    "TIMEOUT": 504,
    "INCOMPATIBLE": 422,
    "AUDIT_FAILED": 500,
}


@dataclass
class ReadonlyStatusConfig:
    root: Path
    grants: dict[str, ReadGrant]
    health_probe: object = None
    ledger_path: str | None = None
    now: object = None
    reader: object = None
    source_timeout_s: float = 2.0
    overall_timeout_s: float = 5.0
    export_fn: object = None
    generated_at: datetime | None = None
    reads: list = field(default_factory=list)


def peer_allowed(host: str) -> bool:
    return host == "127.0.0.1"


def _token_matches(presented: str, expected: str) -> bool:
    try:
        left = presented.encode("utf-8")
        right = expected.encode("utf-8")
    except UnicodeEncodeError:
        return False
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def _grant_for(header: str, grants: dict[str, ReadGrant]) -> ReadGrant | None:
    if not header.startswith("Bearer "):
        return None
    presented = header[7:].strip()
    if not presented:
        return None
    for token, grant in grants.items():
        if _token_matches(presented, token):
            return grant
    return None


def _clock(config: ReadonlyStatusConfig) -> datetime:
    current = config.now() if config.now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _audit(config: ReadonlyStatusConfig, request_id: str, identity: str, outcome: str) -> None:
    if not config.ledger_path:
        return
    from orchestrator_v1.core.ledger import EventLedger
    EventLedger(config.ledger_path).append(
        "FILE_READ",
        None,
        {
            "request_id": request_id,
            "identity": identity,
            "scope": "status-readonly",
            "outcome": outcome,
        },
        actor="jarvis-status-readonly",
    )


def _fit(receipt: dict) -> dict:
    raw = json.dumps(receipt, ensure_ascii=False).encode("utf-8")
    if len(raw) <= _MAX_BYTES:
        return receipt
    receipt = dict(receipt)
    receipt["export"] = None
    receipt["observations"] = list(receipt.get("observations") or [])[:4]
    limits = list(receipt.get("limits") or [])
    if "RESPONSE_TRUNCATED" not in limits:
        limits.append("RESPONSE_TRUNCATED")
    receipt["limits"] = limits[:16]
    return receipt


def project_status(config: ReadonlyStatusConfig, grant: ReadGrant, request_id: str) -> dict:
    current = _clock(config)
    generated = config.generated_at.astimezone(timezone.utc) if config.generated_at else current
    deadline = __import__("time").monotonic() + config.overall_timeout_s
    holder: dict = {}

    def work():
        try:
            kwargs = {
                "timeout_s": config.source_timeout_s,
                "now": current,
                "health_probe": config.health_probe,
                "deadline": deadline,
            }
            if config.reader is not None:
                kwargs["reader"] = config.reader
            holder["packet"] = get_nexus_status(grant, config.root, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - the request boundary classifies it
            holder["error"] = exc

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(config.overall_timeout_s)
    config.reads.append(1)
    if worker.is_alive() or (holder.get("error") and getattr(holder["error"], "args", None) and holder["error"].args[0] == "DEADLINE"):
        receipt = denied_receipt(
            request_id=request_id, outcome="TIMEOUT", identity=grant.caller_id,
            grant_state="VALID",
            expires_at=grant.expires_at.isoformat(timespec="seconds") if grant.expires_at else None,
        )
        receipt["observations"] = [{
            "subject": "request", "state": "UNKNOWN", "value": None,
            "source": "loopback", "verification": "verified",
        }]
        return receipt
    if "error" in holder:
        raise holder["error"]
    receipt = build_receipt(
        holder["packet"], grant, request_id=request_id, generated_at=generated, now=current,
        schema=_EXPORT_SCHEMA, export_fn=config.export_fn or status_export,
    )
    jsonschema.validate(receipt, _RECEIPT_SCHEMA)
    return receipt


def make_handler(config: ReadonlyStatusConfig):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def _send(self, receipt: dict):
            receipt = _fit(receipt)
            try:
                jsonschema.validate(receipt, _RECEIPT_SCHEMA)
            except jsonschema.ValidationError:
                receipt = denied_receipt(
                    request_id=receipt.get("request_id") or uuid.uuid4().hex,
                    outcome="INCOMPATIBLE", identity="unauthenticated", grant_state="ABSENT",
                )
            raw = json.dumps(receipt, ensure_ascii=False).encode("utf-8")
            self.send_response(_HTTP.get(receipt["outcome"], 500))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Request-Id", receipt["request_id"])
            self.end_headers()
            self.wfile.write(raw)

        def _finish(self, receipt: dict):
            try:
                _audit(config, receipt["request_id"], receipt["identity"], receipt["outcome"])
            except Exception:  # noqa: BLE001 - a failed audit does not open a second log
                receipt = denied_receipt(
                    request_id=receipt["request_id"], outcome="AUDIT_FAILED",
                    identity=receipt["identity"], grant_state=receipt["grant"]["state"],
                    expires_at=receipt["grant"].get("expires_at"),
                    revoked=bool(receipt["grant"].get("revoked")),
                )
            self._send(receipt)

        def _malformed(self, request_id: str):
            self._finish(denied_receipt(
                request_id=request_id, outcome="MALFORMED",
                identity="unauthenticated", grant_state="ABSENT",
            ))

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def _dispatch(self, method: str):
            request_id = uuid.uuid4().hex
            if not peer_allowed(self.client_address[0]):
                self._malformed(request_id)
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = -1
            if method != "GET" or self.path != _PATH or length != 0 or self.headers.get("Transfer-Encoding"):
                if length:
                    self.rfile.read(min(length, 1024))
                self._malformed(request_id)
                return
            grant = _grant_for(self.headers.get("Authorization", ""), config.grants)
            if grant is None:
                self._finish(denied_receipt(
                    request_id=request_id, outcome="AUTHORIZATION_DENIED",
                    identity="unauthenticated", grant_state="UNAUTHENTICATED",
                ))
                return
            try:
                grant.require_status(now=_clock(config))
            except PermissionError as exc:
                code = str(exc)
                state = {
                    "GRANT_REVOKED": "REVOKED",
                    "GRANT_EXPIRED": "EXPIRED",
                    "GRANT_EXPIRY_REQUIRED": "EXPIRY_REQUIRED",
                    "SCOPE_REJECTED": "SCOPE_REJECTED",
                }.get(code, "ABSENT")
                self._finish(denied_receipt(
                    request_id=request_id, outcome=code, identity=grant.caller_id,
                    grant_state=state, revoked=grant.revoked,
                    expires_at=grant.expires_at.isoformat(timespec="seconds") if grant.expires_at else None,
                ))
                return
            try:
                receipt = project_status(config, grant, request_id)
            except PermissionError as exc:
                code = str(exc)
                self._finish(denied_receipt(
                    request_id=request_id, outcome=code, identity=grant.caller_id,
                    grant_state="REVOKED" if code == "GRANT_REVOKED" else "EXPIRED",
                    revoked=grant.revoked,
                    expires_at=grant.expires_at.isoformat(timespec="seconds") if grant.expires_at else None,
                ))
                return
            except Exception:  # noqa: BLE001 - the client receives a classified receipt, not a traceback
                receipt = denied_receipt(
                    request_id=request_id, outcome="INCOMPATIBLE",
                    identity=grant.caller_id, grant_state="VALID",
                )
            self._finish(receipt)

    return Handler


def serve_readonly(config: ReadonlyStatusConfig, port: int = 0) -> ThreadingHTTPServer:
    if config.source_timeout_s > 2 or config.overall_timeout_s > 5:
        raise RuntimeError("TIMEOUT_LIMIT")
    if port == 8765:
        raise RuntimeError("LOOPBACK_ONLY")
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(config))
    if server.server_address[0] != "127.0.0.1" or server.server_address[1] == 8765:
        server.server_close()
        raise RuntimeError("LOOPBACK_ONLY")
    return server


def fetch_status(url: str, token: str, timeout: float = 5.0) -> dict:
    """One GET. A closed socket is a client-side transport error, not a server receipt."""
    import urllib.error
    import urllib.request
    request = urllib.request.Request(url, method="GET", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
            return {"transport": "OK", "http_status": response.status, "receipt": body, "retries": 0}
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        return {"transport": "OK", "http_status": exc.code, "receipt": body, "retries": 0}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {
            "transport": "TRANSPORT_ERROR",
            "http_status": None,
            "retries": 0,
            "receipt": denied_receipt(
                request_id=uuid.uuid4().hex, outcome="TRANSPORT_ERROR",
                identity="unauthenticated", grant_state="ABSENT",
            ) | {"observations": [{
                "subject": "request", "state": "TRANSPORT_ERROR", "value": None,
                "source": "client", "verification": "verified",
            }]},
        }
