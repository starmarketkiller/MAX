"""Independent check of the patched file. The coder's exit code is not a verdict."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path


def main() -> int:
    if not os.environ.get("NEXUS_CLAIM_TOKEN"):
        return 2
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    path = Path(request["path"])
    if request["mode"] == "bind":
        spec = importlib.util.spec_from_file_location("bound_gate", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        gate = module.Gate()
        same = gate.recover(request["attempt_id"]) == "HISTORICAL_ACCEPTED"
        other = gate.recover("b" * 32) == "ATTEMPT_MISMATCH"
        decision = "APPROVE" if same and other else "REJECT"
    else:
        text = path.read_text(encoding="utf-8")
        decision = "APPROVE" if request["next_task_id"] in text and request["attempt_id"] in text else "REJECT"
    print(json.dumps({"decision": decision, "reviewer": "independent-reviewer",
                      "pid": os.getpid(), "kind": "deterministic"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
