"""One step of the isolated concurrent-claim candidate.

The production dispatcher is not imported. The production TaskQueue file is
not modified.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from jarvis_v1.dispatch.concurrent_claim import ConcurrentClaims


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--step", required=True)
    parser.add_argument("--task", default="TASK_WAVE03")
    parser.add_argument("--owner", default="worker-a")
    parser.add_argument("--key", default="wave03-key")
    parser.add_argument("--lease", type=float, default=30)
    parser.add_argument("--token", default="")
    parser.add_argument("--summary", default="rapporto sintetico")
    args = parser.parse_args(argv)
    claims = ConcurrentClaims(Path(args.root))
    caps = ["synthetic_noop"]
    if args.step == "create-escalation":
        caps = ["synthetic_noop", "start_real_agent"]
    if args.step in {"create", "create-escalation"}:
        result = claims.create(args.task, key=args.key, capabilities=caps)
    elif args.step == "claim":
        result = claims.claim(args.owner, lease_s=args.lease)
    elif args.step == "hold":
        result = claims.claim(args.owner, lease_s=args.lease)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        time.sleep(30)
        return 0 if result.get("ok") else 1
    elif args.step == "heartbeat":
        result = claims.heartbeat(args.task, args.token)
    elif args.step == "report":
        result = claims.report(args.task, args.token, args.summary)
    elif args.step == "reject":
        result = claims.reject(args.task)
    elif args.step == "reconcile":
        result = claims.reconcile()
        record = claims.adapter.queue.get(args.task)
        result["state"] = record["state"]
    else:
        result = {"ok": False, "error": "unknown_step"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
