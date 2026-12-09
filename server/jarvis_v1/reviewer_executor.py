"""Independent check of the patched file. The coder's exit code is not a verdict."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    if not os.environ.get("NEXUS_CLAIM_TOKEN"):
        return 2
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if request["mode"] == "packet":
        root = Path(request["repo"])
        locked = all(
            hashlib.sha256((root / item["path"]).read_bytes()).hexdigest() == item["sha256"]
            for item in request["locked"])
        code = (root / "build_packet.py").read_text(encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--noconftest"],
            cwd=str(root), capture_output=True, text=True, timeout=60, check=False)
        decision = "APPROVE" if locked and proc.returncode == 0 and "subprocess" not in code else "REJECT"
        print(json.dumps({"decision": decision, "reviewer": "independent-reviewer",
                          "pid": os.getpid(), "kind": "deterministic"}))
        return 0
    path = Path(request["path"])
    if request["mode"] == "bind":
        spec = importlib.util.spec_from_file_location("bound_gate", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        gate = module.Gate()
        same = gate.recover(request["attempt_id"]) == "HISTORICAL_ACCEPTED"
        other = gate.recover("b" * 32) == "ATTEMPT_MISMATCH"
        decision = "APPROVE" if same and other else "REJECT"
    elif request["mode"] == "status":
        text = path.read_text(encoding="utf-8")
        decision = "APPROVE" if all((
            f'ROUTE = "{request["route"]}"' in text,
            request["next_task_id"] in text,
            request["attempt_id"] in text,
            "MODEL_AUTHOR = False" in text,
            "qwen3:0.6b" not in text,
            request["knowledge_sha256"] in text,
            f'GROQ = "{request["groq"]}"' in text,
            f'REVIEW_LEVEL = "{request["review_level"]}"' in text,
            "UNAUTHORIZED_HELD = True" in text,
            f'PLAN_ROWS = {request["plan_rows"]}' in text,
        )) else "REJECT"
    else:
        text = path.read_text(encoding="utf-8")
        decision = "APPROVE" if request["next_task_id"] in text and request["attempt_id"] in text else "REJECT"
    print(json.dumps({"decision": decision, "reviewer": "independent-reviewer",
                      "pid": os.getpid(), "kind": "deterministic"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
