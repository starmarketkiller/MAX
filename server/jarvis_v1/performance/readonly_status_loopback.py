"""Loopback read of one structured status receipt.

This is not a second orchestrator and it does not start the chat gateway.
GET /v1/jarvis/status is the only route. The bearer accepted here is not a
chat or mission permission. Nothing is written unless the caller passes a
ledger path for a test perimeter.
"""
from __future__ import annotations

import hmac
import http.client
import json
import socket
import threading
import time
import urllib.parse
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
FIX_VERSION = "READONLY-STATUS-FIX-02"
CONTRACT_DEADLINE_S = 5.0
AUTHORIZED_HOST = "127.0.0.1"
FORBIDDEN_PORTS = frozenset({8765, 8766})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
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


def _timeout_receipt(grant: ReadGrant, request_id: str) -> dict:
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


def project_status(config: ReadonlyStatusConfig, grant: ReadGrant, request_id: str, deadline: float | None = None) -> dict:
    current = _clock(config)
    generated = config.generated_at.astimezone(timezone.utc) if config.generated_at else current
    if deadline is None:
        deadline = time.monotonic() + min(float(config.overall_timeout_s), CONTRACT_DEADLINE_S)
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

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        config.reads.append(1)
        return _timeout_receipt(grant, request_id)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(remaining)
    config.reads.append(1)
    if (time.monotonic() >= deadline or worker.is_alive()
            or (holder.get("error") and getattr(holder["error"], "args", None) and holder["error"].args[0] == "DEADLINE")):
        return _timeout_receipt(grant, request_id)
    if "error" in holder:
        raise holder["error"]
    receipt = build_receipt(
        holder["packet"], grant, request_id=request_id, generated_at=generated, now=current,
        schema=_EXPORT_SCHEMA, export_fn=config.export_fn or status_export,
    )
    if time.monotonic() >= deadline:
        return _timeout_receipt(grant, request_id)
    jsonschema.validate(receipt, _RECEIPT_SCHEMA)
    if time.monotonic() >= deadline:
        return _timeout_receipt(grant, request_id)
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
            self.close_connection = True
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
            deadline = time.monotonic() + min(float(config.overall_timeout_s), CONTRACT_DEADLINE_S)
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
                if time.monotonic() >= deadline:
                    self._finish(_timeout_receipt(grant, request_id))
                    return
                receipt = project_status(config, grant, request_id, deadline)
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


class DestinationRejected(Exception):
    """The token was not attached to a request."""


def validate_destination(url: str, authorized_port: int) -> str:
    """Return the one canonical loopback URL, or reject before any socket exists.

    The authorized destination is exactly
    ``http://127.0.0.1:<authorized_port>/v1/jarvis/status``.
    """
    if isinstance(authorized_port, bool) or not isinstance(authorized_port, int):
        raise DestinationRejected()
    if authorized_port < 1 or authorized_port > 65535 or authorized_port in FORBIDDEN_PORTS:
        raise DestinationRejected()
    if not isinstance(url, str) or not url or url != url.strip():
        raise DestinationRejected()
    if any(character in url for character in " \t\r\n\\@#?%"):
        raise DestinationRejected()
    parts = urllib.parse.urlsplit(url)
    canonical = f"http://{AUTHORIZED_HOST}:{authorized_port}{_PATH}"
    if parts.scheme != "http" or parts.username is not None or parts.password is not None:
        raise DestinationRejected()
    if parts.hostname != AUTHORIZED_HOST or parts.netloc != f"{AUTHORIZED_HOST}:{authorized_port}":
        raise DestinationRejected()
    if parts.port != authorized_port or parts.path != _PATH or parts.query or parts.fragment:
        raise DestinationRejected()
    if url != canonical:
        raise DestinationRejected()
    return canonical


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("DEADLINE")
    return left


def _arm(conn: http.client.HTTPConnection, deadline: float) -> None:
    left = _remaining(deadline)
    conn.timeout = left
    if conn.sock is not None:
        conn.sock.settimeout(left)


def _recv_until(sock: socket.socket, deadline: float, limit: int, terminator: bytes | None) -> bytes:
    """Read one byte at a time under the original monotonic deadline.

    The socket timeout is always the time still left. A fragment that arrives
    before that instant does not open a new inactivity budget.
    """
    data = bytearray()
    while len(data) < limit:
        if time.monotonic() >= deadline:
            raise TimeoutError("DEADLINE")
        sock.settimeout(_remaining(deadline))
        try:
            block = sock.recv(1)
        except (TimeoutError, socket.timeout) as exc:
            raise TimeoutError("DEADLINE") from exc
        if not block:
            break
        data += block
        if terminator is not None and data.endswith(terminator):
            break
    return bytes(data)


def _response_from_socket(sock: socket.socket, deadline: float) -> tuple[int, bytes]:
    raw_headers = _recv_until(sock, deadline, _MAX_BYTES, b"\r\n\r\n")
    if b"\r\n\r\n" not in raw_headers:
        if time.monotonic() >= deadline:
            raise TimeoutError("DEADLINE")
        raise http.client.HTTPException("HEADERS")
    if time.monotonic() >= deadline:
        raise TimeoutError("DEADLINE")
    head = raw_headers.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1", "replace")
    lines = head.split("\r\n")
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise http.client.HTTPException("STATUS")
    status = int(parts[1])
    if status in _REDIRECTS:
        raise DestinationRejected()
    headers = {}
    for line in lines[1:]:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        headers[name.strip().lower()] = value.strip()
    if "content-length" in headers:
        try:
            length = int(headers["content-length"])
        except ValueError as exc:
            raise http.client.HTTPException("LENGTH") from exc
        if length < 0:
            raise http.client.HTTPException("LENGTH")
        length = min(length, _MAX_BYTES)
    else:
        length = _MAX_BYTES
    if time.monotonic() >= deadline:
        raise TimeoutError("DEADLINE")
    return status, _recv_until(sock, deadline, length, None)


def _mark(exc: BaseException, sent: bool) -> None:
    try:
        exc.token_transmitted = sent  # type: ignore[attr-defined]
    except Exception:
        return


def _exchange(port: int, token: str, deadline: float) -> tuple[int, bytes]:
    """One direct connection. Proxies and redirects are not used."""
    conn = http.client.HTTPConnection(AUTHORIZED_HOST, port, timeout=_remaining(deadline))
    sent = False
    try:
        conn.connect()
        _arm(conn, deadline)
        conn.request(
            "GET", _PATH,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Connection": "close",
            },
        )
        sent = True
        if conn.sock is None:
            raise http.client.HTTPException("SOCKET")
        return _response_from_socket(conn.sock, deadline)
    except DestinationRejected:
        raise
    except TimeoutError as exc:
        marked = TimeoutError("DEADLINE")
        _mark(marked, sent)
        raise marked from exc
    except (OSError, http.client.HTTPException) as exc:
        _mark(exc, sent)
        raise
    finally:
        conn.close()


def _client_stop(transport: str, outcome: str) -> dict:
    receipt = None
    if outcome in {"TRANSPORT_ERROR", "TIMEOUT"}:
        receipt = denied_receipt(
            request_id=uuid.uuid4().hex, outcome=outcome,
            identity="unauthenticated", grant_state="ABSENT",
        )
        receipt["observations"] = [{
            "subject": "request",
            "state": "TRANSPORT_ERROR" if outcome == "TRANSPORT_ERROR" else "UNKNOWN",
            "value": None,
            "source": "client",
            "verification": "verified",
        }]
    return {
        "transport": transport,
        "http_status": None,
        "receipt": receipt,
        "retries": 0,
        "redirect_followed": False,
        "token_transmitted": False,
        "fix_version": FIX_VERSION,
    }


def fetch_status(url: str, token: str, *, authorized_port: int, timeout: float = CONTRACT_DEADLINE_S,
                 _transmit=None) -> dict:
    """One GET to the explicitly authorized loopback URL.

    The destination is checked before the token is attached. The whole
    exchange shares one monotonic deadline of at most five seconds.
    """
    budget = CONTRACT_DEADLINE_S if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) else timeout
    if budget <= 0 or budget > CONTRACT_DEADLINE_S:
        budget = CONTRACT_DEADLINE_S
    deadline = time.monotonic() + budget
    try:
        validate_destination(url, authorized_port)
    except DestinationRejected:
        return _client_stop("DESTINATION_REJECTED", "DESTINATION_REJECTED")
    transmit = _transmit or _exchange
    try:
        status, body = transmit(authorized_port, token, deadline)
    except DestinationRejected:
        stopped = _client_stop("DESTINATION_REJECTED", "DESTINATION_REJECTED")
        stopped["token_transmitted"] = True
        return stopped
    except TimeoutError as exc:
        stopped = _client_stop("TIMEOUT", "TIMEOUT")
        stopped["token_transmitted"] = bool(getattr(exc, "token_transmitted", False))
        return stopped
    except (OSError, http.client.HTTPException) as exc:
        stopped = _client_stop("TRANSPORT_ERROR", "TRANSPORT_ERROR")
        stopped["token_transmitted"] = bool(getattr(exc, "token_transmitted", False))
        return stopped
    if time.monotonic() >= deadline:
        stopped = _client_stop("TIMEOUT", "TIMEOUT")
        stopped["token_transmitted"] = True
        return stopped
    try:
        receipt = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        stopped = _client_stop("TRANSPORT_ERROR", "TRANSPORT_ERROR")
        stopped["token_transmitted"] = True
        return stopped
    return {
        "transport": "OK",
        "http_status": status,
        "receipt": receipt,
        "retries": 0,
        "redirect_followed": False,
        "token_transmitted": True,
        "fix_version": FIX_VERSION,
    }
