"""Concurrent recovery contender. Fixture identity is not real VEGETA or OWNER admission."""
import json
import os
import sys
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


def main():
    ready = Path(os.environ["OAC_PR10_READY"])
    go = Path(os.environ["OAC_PR10_GO"])
    ready.write_text("1", encoding="utf-8")
    deadline = time.time() + 20
    while time.time() < deadline and not go.exists():
        time.sleep(0.01)
    from jarvis_v1.minimum import loop
    out = loop.run_mission()
    task = loop.queue().get("TASK_OAC_011")
    claim = task.get("dispatch_claim") or {}
    print(json.dumps({
        "pid": os.getpid(),
        "outcome": out.get("outcome"),
        "reason": out.get("reason"),
        "owner_id": claim.get("owner_id"),
        "generation": claim.get("generation"),
        "logical": claim.get("token"),
        "fence": claim.get("executor_fence"),
        "state": task.get("state"),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
