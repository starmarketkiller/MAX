"""One step of a fake worker. The production dispatcher is not imported."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from jarvis_v1.dispatch.agent_protocol import AgentProtocol, build_message
from jarvis_v1.dispatch.desktop_adapter import DesktopDispatchAdapter
from jarvis_v1.dispatch.file_lock import ProcessLock


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--step", required=True)
    parser.add_argument("--task", default="TASK_WAVE02")
    parser.add_argument("--owner", default="worker-a")
    parser.add_argument("--correlation", default="corr-wave02")
    parser.add_argument("--wait-file", default="")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.wait_file:
        waited = 0.0
        while not Path(args.wait_file).exists():
            time.sleep(0.02)
            waited += 0.02
            if waited > 10:
                print(json.dumps({"ok": False, "error": "wait_timeout"}))
                return 1
    adapter = DesktopDispatchAdapter(root)
    if args.step == "hold-running":
        with ProcessLock(root / "adapter.lock"):
            result = _step(adapter, args)
        time.sleep(30)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    with ProcessLock(root / "adapter.lock"):
        result = _step(adapter, args)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok", True) else 1


def _step(adapter, args):
    if args.step == "create":
        return adapter.create_request(args.task, "richiesta simulata dalla chat", explicit=True,
                                      requested_capabilities=["synthetic_noop"])
    if args.step == "create-escalation":
        return adapter.create_request(args.task, "richiesta simulata dalla chat", explicit=True,
                                      requested_capabilities=["synthetic_noop", "read_vault"])
    if args.step == "approve":
        return adapter.approve(args.task, explicit=True)
    if args.step == "approve-implicit":
        return adapter.approve(args.task, explicit=False)
    if args.step == "claim":
        record = adapter.claim(args.owner)
        return {"ok": record is not None, "claimed": bool(record),
                "task_id": None if record is None else record["task_id"]}
    if args.step == "run":
        record = _owned(adapter, args.task, args.owner)
        return adapter.run_fake(record, lambda _record: {"summary": "report sintetico"})
    if args.step == "timeout":
        record = _owned(adapter, args.task, args.owner)
        def expire(_record):
            raise TimeoutError("budget")
        return adapter.run_fake(record, expire)
    if args.step == "mark-running" or args.step == "hold-running":
        record = _owned(adapter, args.task, args.owner)
        adapter.queue.transition(args.task, "RUNNING", executor=args.owner)
        adapter.ledger.append("TASK_EXECUTION_STARTED", args.task, {"executor": args.owner},
                              actor=args.owner)
        return {"ok": True, "state": "RUNNING", "token_present": bool(record.get("dispatch_claim"))}
    if args.step == "review-reject":
        record = adapter.queue.get(args.task)
        protocol = AgentProtocol(adapter, {args.owner: "verified:" + args.owner,
                                           "reviewer": "verified:reviewer"})
        message = build_message(
            task_id=args.task, execution_id=record["dispatch_claim"]["token"],
            sender_id="reviewer", recipient="ledger", permissions=["synthetic_noop"],
            baseline="c5640d9", artifact={"summary": "respinto"}, state="review_rejected",
            correlation_id=args.correlation)
        outcome = protocol.deliver(message, connected=True, artifact={"summary": "respinto"})
        return {"ok": True, **outcome}
    if args.step == "report-message":
        record = adapter.queue.get(args.task)
        protocol = AgentProtocol(adapter, {args.owner: "verified:" + args.owner})
        artifact = {"summary": "report sintetico"}
        message = build_message(
            task_id=args.task, execution_id=(record.get("dispatch_claim") or {}).get("token") or "released",
            sender_id=args.owner, recipient="ledger", permissions=["synthetic_noop"],
            baseline="c5640d9", artifact=artifact, state="report",
            correlation_id=args.correlation)
        outcome = protocol.deliver(message, connected=True, artifact=artifact)
        return {"ok": outcome.get("applied", False) or outcome.get("reason") == "duplicate", **outcome}
    if args.step == "recover":
        recovered = adapter.recover_uncertain(args.owner)
        return {"ok": True, "recovered": recovered, "state": adapter.status(args.task)["state"]}
    if args.step == "status":
        return {"ok": True, **adapter.status(args.task)}
    return {"ok": False, "error": "unknown_step"}


def _owned(adapter, task_id, owner):
    record = adapter.queue.get(task_id)
    claim = record.get("dispatch_claim") or {}
    if claim.get("owner_id") != owner:
        raise AssertionError("claim owner mismatch")
    return record


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - one JSON line for the parent process
        print(json.dumps({"ok": False, "error": type(exc).__name__}))
        sys.exit(1)
