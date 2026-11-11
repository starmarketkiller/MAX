#!/usr/bin/env python3
"""Local chat spine. Text in, existing gateway reply out.

Usage:
    python scripts/jv01_local_chat.py --text "Ciao"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from jarvis_v1.local_chat_cli import (  # noqa: E402
    default_diag_path,
    explain,
    load_local_gateway_env,
    run_turn,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Chat locale via il gateway Jarvis gia' in esecuzione.")
    parser.add_argument("--text", default=None, help="Messaggio. Se assente, legge stdin.")
    parser.add_argument("--timeout", type=float, default=None, help="Timeout client in secondi.")
    parser.add_argument("--diag", default=None, help="JSONL diagnostico. Default: LocalBridge/jv01_chat_diag.jsonl.")
    args = parser.parse_args(argv)
    text = args.text if args.text is not None else sys.stdin.read()
    load_local_gateway_env()
    diag_path = Path(args.diag) if args.diag else default_diag_path()
    result = run_turn(text, timeout=args.timeout, diag_path=diag_path)
    if result.get("ok"):
        sys.stdout.buffer.write((result["reply"].rstrip() + "\n").encode("utf-8", errors="replace"))
        return 0
    sys.stderr.buffer.write((explain(result) + "\n").encode("utf-8", errors="replace"))
    return 2 if result.get("error") == "EMPTY_TEXT" else 1


if __name__ == "__main__":
    raise SystemExit(main())
