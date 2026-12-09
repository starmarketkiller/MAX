"""Candidate desktop client. Stdlib only: no Jarvis service and no SDK.

The window and the one-shot mode share exchange() and render(). A failed
connection stays an error. It is never shown as a completed mission.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import socket
import time

PLAN_BODY = b'{"command":"/mission run plan"}'
STATUS_BODY = b'{"command":"/trial/status"}'
_SIGN_PATH = "/desktop/plan"
_BRIDGE_ID = "desktop-candidate"


def sign(secret: str, body: bytes, *, timestamp: int | None = None, nonce: str | None = None) -> dict:
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    token = nonce or secrets.token_hex(16)
    digest = hashlib.sha256(body).hexdigest()
    canonical = "\n".join(["POST", _SIGN_PATH, str(stamp), token, digest])
    signature = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "bridge_id": _BRIDGE_ID,
        "method": "POST",
        "path": _SIGN_PATH,
        "timestamp": stamp,
        "nonce": token,
        "signature": signature,
        "body": body.decode("utf-8"),
    }


def exchange(host: str, port: int, secret: str, body: bytes, *, timeout: float = 20) -> dict:
    payload = json.dumps(sign(secret, body)).encode("utf-8") + b"\n"
    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as connection:
            connection.settimeout(timeout)
            connection.sendall(payload)
            data = b""
            while b"\n" not in data and len(data) < 65536:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                data += chunk
        if not data:
            return {"ok": False, "code": "LINK_LOST", "error": "empty"}
        return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    except (TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
        return {"ok": False, "code": "LINK_LOST", "error": type(exc).__name__}


def render(payload: dict) -> str:
    if payload.get("code") == "STATUS":
        return "\n".join([
            "servizio presente",
            f"pid {payload.get('pid')}",
            f"interprete {payload.get('interpreter')}",
            f"prova {payload.get('trial_id')}",
            f"esposte {payload.get('exposed')}",
        ])
    if not payload.get("ok"):
        absent = payload.get("code") in {"LINK_LOST", "LINK_DISABLED"}
        return "\n".join([
            "servizio assente" if absent else "servizio presente",
            f"ERRORE {payload.get('code')}",
            "nessun esito di missione",
        ])
    return "\n".join([
        "servizio presente",
        f"task {payload.get('task_id')}",
        f"stato {payload.get('status')}",
        f"proposte {payload.get('proposal_count')}",
        f"piano {payload.get('plan_state')}",
        f"provenienza {payload.get('provenance')}",
        f"eseguito {payload.get('executed_this_request')}",
        f"capability {payload.get('capability_id')}",
        f"errori {payload.get('errors')}",
        f"master {payload.get('master_sha256')}",
        f"telemetry {payload.get('telemetry_code')}",
    ])


class CandidateView:
    """Small window. Tests can read the text after present()."""

    def __init__(self):
        import tkinter as tk

        self.root = tk.Tk()
        self.root.title("Jarvis candidato JV-ORCH-10")
        self.box = tk.Text(self.root, height=16, width=72)
        self.box.pack()
        self.root.update()

    def present(self, payload: dict) -> str:
        text = render(payload)
        self.box.delete("1.0", "end")
        self.box.insert("1.0", text)
        self.root.update()
        return text

    def close(self) -> None:
        self.root.destroy()


def once(host: str, port: int, secret: str, *, widget: bool, timeout: float,
         body: bytes = PLAN_BODY) -> int:
    payload = exchange(host, port, secret, body, timeout=timeout)
    text = render(payload)
    print(text)
    if widget:
        try:
            view = CandidateView()
            shown = view.present(payload)
            print("WIDGET_OK")
            print(shown.splitlines()[0])
            view.close()
        except Exception as exc:
            print(f"WIDGET_UNAVAILABLE {type(exc).__name__}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--secret-file", required=True)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--widget", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--timeout", type=float, default=20)
    args = parser.parse_args(argv)
    secret = open(args.secret_file, encoding="utf-8").read().strip()
    if not args.offline and args.port <= 0:
        parser.error("port is required")
    if args.offline:
        payload = {"ok": False, "code": "LINK_DISABLED"}
        text = render(payload)
        print(text)
        if args.widget:
            view = CandidateView()
            print("WIDGET_OK")
            print(view.present(payload).splitlines()[0])
            view.close()
        return 0
    if args.once:
        return once(
            args.host, args.port, secret, widget=args.widget, timeout=args.timeout,
            body=STATUS_BODY if args.status else PLAN_BODY)
    import tkinter as tk

    root = tk.Tk()
    root.title("Jarvis candidato JV-ORCH-10")
    box = tk.Text(root, height=16, width=72)
    box.pack()
    box.insert("1.0", "servizio non interrogato\n")

    def _show(body: bytes):
        payload = exchange(args.host, args.port, secret, body, timeout=args.timeout)
        box.delete("1.0", "end")
        box.insert("1.0", render(payload))

    tk.Button(root, text="Stato del servizio", command=lambda: _show(STATUS_BODY)).pack()
    tk.Button(root, text="Consulta il piano", command=lambda: _show(PLAN_BODY)).pack()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
