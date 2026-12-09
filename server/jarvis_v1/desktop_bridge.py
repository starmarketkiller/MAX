"""Loopback trial from a candidate desktop to the existing JarvisService.

The listener binds 127.0.0.1 only when NEXUS_DESKTOP_TRIAL=1. Authentication
is the HMAC check already implemented by LocalAgentBridge. The operator name
comes from NEXUS_MISSION_OPERATORS and is bound by this process. A name inside
the request does not authenticate anyone. The admin fallback is refused.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.bridge_secret import ensure_trial_dir, load_or_create
from jarvis_v1.desktop_capability import EXPOSED, PLAN_BODY, exposed_bodies

STATUS_BODY = b'{"command":"/trial/status"}'
_ALLOWED = exposed_bodies() | {STATUS_BODY}
_SIGN_PATH = "/desktop/plan"
_BRIDGE_ID = "desktop-candidate"
_TRIAL_ID = "jv-orch-11"
_OPERATOR_ENV = "NEXUS_MISSION_OPERATORS"
_FLAG = "NEXUS_DESKTOP_TRIAL"


def trial_operator(raw: str | None) -> str:
    """One explicit server operator. The name admin is not accepted."""
    names = [part.strip() for part in (raw or "").split(",") if part.strip()]
    if len(names) != 1 or names[0].casefold() == "admin":
        raise PermissionError("BLOCKED_AUTH_BOUNDARY")
    return names[0]


def project_result(response: dict) -> dict:
    """Fields the candidate window may show. No document text and no paths."""
    details = response.get("details") or {}
    source = details.get("source") or {}
    telemetry = details.get("telemetry") or {}
    spans = telemetry.get("spans") or []
    span = spans[0] if spans else {}
    return {
        "ok": True,
        "task_id": response.get("task_id"),
        "status": response.get("status"),
        "capability_id": details.get("capability_id"),
        "provider_id": details.get("provider_id"),
        "provenance": details.get("provenance"),
        "plan_state": details.get("plan_state"),
        "proposal_count": details.get("proposal_count"),
        "executed_this_request": details.get("executed_this_request"),
        "errors": list(details.get("errors") or []),
        "ledger_ref": details.get("ledger_ref"),
        "duration_seconds": details.get("duration_seconds"),
        "master_sha256": source.get("master_sha256"),
        "report_sha256": source.get("report_sha256"),
        "manifest_sha256": source.get("manifest_sha256"),
        "telemetry_code": telemetry.get("code"),
        "trace_id": span.get("trace_id") if isinstance(span, dict) else None,
        "master_test_executed": details.get("master_test_executed"),
    }


class DesktopBridge:
    """One temporary listener. It does not own a second queue or ledger."""

    def __init__(self, service, secret: str, operator: str, *, state_path: Path,
                 expires_at: float, trial_id: str = _TRIAL_ID):
        from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1

        self.service = service
        self.operator = operator
        self.expires_at = float(expires_at)
        self.trial_id = trial_id
        self.authenticator = LocalAgentBridgeV1(
            service.orchestrator, state_path=Path(state_path), secret=secret)

    def handle_line(self, line: bytes, *, now: float | None = None) -> dict:
        from jarvis_v1.service import bind_server_operator, reset_server_operator

        current = time.time() if now is None else now
        try:
            envelope = json.loads(line.decode("utf-8"))
            body = envelope["body"].encode("utf-8")
            self.authenticator.verify_request(
                bridge_id=envelope.get("bridge_id"),
                method="POST",
                path=_SIGN_PATH,
                timestamp=envelope.get("timestamp"),
                nonce=envelope.get("nonce"),
                body=body,
                signature=envelope.get("signature"),
            )
        except (PermissionError, RuntimeError, KeyError, json.JSONDecodeError, UnicodeError):
            return {"ok": False, "code": "UNAUTHORIZED"}
        if body not in _ALLOWED:
            return {"ok": False, "code": "COMMAND_REJECTED"}
        if current >= self.expires_at:
            return {"ok": False, "code": "TRIAL_EXPIRED"}
        if body == STATUS_BODY:
            return {
                "ok": True,
                "code": "STATUS",
                "service_state": "present",
                "trial_id": self.trial_id,
                "pid": os.getpid(),
                "interpreter": sys.executable,
                "expires_at": self.expires_at,
                "exposed": [row["capability_id"] for row in EXPOSED if row.get("exposed") is True],
            }
        if os.environ.get(_FLAG) != "1":
            return {"ok": False, "code": "LINK_DISABLED"}
        message = {
            "message_id": f"desk-{uuid.uuid4().hex[:12]}",
            "user_id": self.operator,
            "channel": "WEB",
            "conversation_id": f"desktop-trial:{self.trial_id}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "input_type": "TEXT",
            "text": EXPOSED[0]["operation"],
            "attachments": [],
            "reply_to": None,
            "request_class": "COMMAND",
            "priority": "NORMAL",
            "metadata": {},
        }
        token = bind_server_operator(self.operator)
        try:
            response = self.service.handle(message)
        except PermissionError:
            return {"ok": False, "code": "UNAUTHORIZED"}
        finally:
            reset_server_operator(token)
        return project_result(response)

    def adopt_secret(self, secret: str) -> None:
        """Use a secret already stored by the protected rotation. Not a command."""
        if not isinstance(secret, str) or len(secret) < 32:
            raise PermissionError("SECRET_CORRUPT")
        self.authenticator.secret = secret


def serve(bridge: DesktopBridge, endpoint_path: Path, stop_path: Path) -> None:
    """Accept one JSON line per connection. Stop when stop_path appears."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    listener.settimeout(0.2)
    port = listener.getsockname()[1]
    endpoint_path.write_text(json.dumps({
        "trial_id": bridge.trial_id,
        "host": "127.0.0.1",
        "port": port,
        "pid": os.getpid(),
        "interpreter": sys.executable,
        "expires_at": bridge.expires_at,
    }), encoding="utf-8")
    try:
        while not stop_path.exists():
            try:
                connection, address = listener.accept()
            except socket.timeout:
                continue
            with connection:
                if address[0] != "127.0.0.1":
                    continue
                connection.settimeout(30)
                try:
                    data = b""
                    while b"\n" not in data and len(data) < 8192:
                        chunk = connection.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    line = data.split(b"\n", 1)[0]
                    reply = bridge.handle_line(line)
                except (TimeoutError, socket.timeout, OSError):
                    reply = {"ok": False, "code": "LINK_LOST"}
                connection.sendall((json.dumps(reply) + "\n").encode("utf-8"))
    finally:
        listener.close()


def _maybe_enable_telemetry() -> None:
    """Process-local import path. The desktop process never receives it."""
    if os.environ.get("NEXUS_OTEL_TRIAL") != "1":
        return
    site = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\.venv-otel\Lib\site-packages")
    if site.is_dir() and str(site) not in sys.path:
        sys.path.insert(0, str(site))


def main() -> int:
    if os.environ.get(_FLAG) != "1":
        print("LINK_DISABLED")
        return 2
    try:
        operator = trial_operator(os.environ.get(_OPERATOR_ENV))
    except PermissionError as exc:
        print(str(exc))
        return 3
    try:
        trial_dir = ensure_trial_dir(Path(os.environ["NEXUS_DESKTOP_TRIAL_DIR"]))
        secret = load_or_create(trial_dir)
    except PermissionError as exc:
        print(str(exc))
        return 4
    _maybe_enable_telemetry()
    from jarvis_v1.service import JarvisService

    service = JarvisService(
        str(trial_dir / "queue.json"),
        str(trial_dir / "ledger.jsonl"),
        str(trial_dir / "conversation.json"),
    )
    bridge = DesktopBridge(
        service, secret, operator,
        state_path=trial_dir / "bridge_state.json",
        expires_at=time.time() + 900,
    )
    serve(bridge, trial_dir / "endpoint.json", trial_dir / "stop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
