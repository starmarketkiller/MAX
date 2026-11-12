#!/usr/bin/env python3
"""Ask a grounded local question. Does not open a gateway route."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from jarvis_v1.awareness.export_status import status_export  # noqa: E402
from jarvis_v1.awareness.grant import ReadGrant  # noqa: E402
from jarvis_v1.awareness.grounding import answer  # noqa: E402
from jarvis_v1.local_chat_cli import load_local_gateway_env, run_turn  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Grounded local Jarvis question")
    parser.add_argument("--text", required=True)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    grant = ReadGrant("local-operator", "cli",
                      frozenset({"get_nexus_status", "list_active_missions", "get_mission_report"}),
                      session_generation=1)

    def ask(prompt):
        if not args.live:
            return {"reply": "modalita sintetica"}
        load_local_gateway_env()
        return run_turn(prompt, timeout=110, diag_path=None)

    result = answer(args.text, grant, ROOT, ask=ask)
    packet = result.get("packet") or {}
    summary = {
        "state": result.get("state"),
        "source": packet.get("source"),
        "observed_at": packet.get("observed_at"),
        "limits": packet.get("limits"),
        "model_used": result.get("model_used"),
        "model_grounded": result.get("model_grounded"),
        "model_error": result.get("model_error"),
        "reply_chars": len(result.get("reply") or ""),
    }
    sys.stderr.write(json.dumps(summary, ensure_ascii=True) + "\n")
    if result.get("reply"):
        sys.stdout.write(result["reply"].rstrip() + "\n")
    export = status_export(packet or {"facts": []}, grant, generated_at=datetime.now(timezone.utc))
    if export["capabilities"] or export["missions"]["authorized"]:
        return 2
    return 0 if result.get("reply") else 1


if __name__ == "__main__":
    raise SystemExit(main())
