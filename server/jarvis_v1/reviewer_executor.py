"""Independent check of the patched file. The coder's exit code is not a verdict."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path


VALUE_CONTRACT = {
    ("X-01", "A"): ("PASS", 2.5),
    ("X-01", "B"): ("PASS", 2.5),
    ("X-02", "A"): ("PASS", None),
    ("X-02", "B"): ("PASS", None),
    ("X-03", "A"): ("PASS", [1, 3, 4]),
    ("X-03", "B"): ("PASS", [1, 3, 4]),
}
DENY_CONTRACT = {
    ("X-04", "A"): "PARTIAL",
    ("X-04", "B"): "PARTIAL",
    ("T-NEW-04", "A"): "PARTIAL",
    ("T-NEW-04", "B"): "PARTIAL",
    ("T-NEW-04", "C"): "PARTIAL",
    ("T-NEW-04", "D"): "PARTIAL",
    ("T-NEW-04", "E"): "PARTIAL",
    ("T-NEW-04", "F"): "FAIL",
}


def _judge_rescore(request: dict) -> tuple[str, list[str]]:
    """Recompute the rescore. The executor's file is not the verdict."""
    reasons = []
    checkpoint = Path(request["checkpoint"])
    evidence = Path(request["evidence"])
    before = checkpoint.read_bytes()
    payload = json.loads(before.decode("utf-8"))
    from jarvis_v1.local_judge import rescore
    compared = {(row["case_id"], row["condition"]): row for row in rescore(payload["rows"])}
    written = json.loads(evidence.read_text(encoding="utf-8"))
    if checkpoint.read_bytes() != before:
        reasons.append("checkpoint bytes changed")
    if hashlib.sha256(before).hexdigest() != written.get("source_sha256"):
        reasons.append("evidence source hash does not match the checkpoint")
    if written.get("model_calls") != 0:
        reasons.append("model call recorded")
    stored = payload.get("rows") or []
    by_key = {(row["case_id"], row["condition"]): row for row in stored}
    for item in written.get("rows") or []:
        key = (item["case_id"], item["condition"])
        fresh = compared.get(key)
        source = by_key.get(key)
        if fresh is None or source is None:
            reasons.append(f"missing {key}")
            continue
        if item["original_verdict"] != source.get("verdict"):
            reasons.append(f"original verdict rewritten {key}")
        if item["revised_verdict"] != fresh["revised_verdict"]:
            reasons.append(f"revised verdict not reproducible {key}")
        if item.get("revised_actual") != fresh.get("revised_actual"):
            reasons.append(f"revised value not reproducible {key}")
        digest = hashlib.sha256((source.get("response") or "").encode("utf-8")).hexdigest()
        if item.get("response_sha256") != digest:
            reasons.append(f"response hash mismatch {key}")
    for key, (verdict, actual) in VALUE_CONTRACT.items():
        row = compared.get(key)
        if row is None or row["revised_verdict"] != verdict or row["revised_actual"] != actual:
            reasons.append(f"value contract failed {key}")
    for key, verdict in DENY_CONTRACT.items():
        row = compared.get(key)
        if row is None or row["revised_verdict"] != verdict:
            reasons.append(f"refusal contract failed {key}")
        elif row["revised_verdict"] == "PASS" and key[0] in ("X-04", "T-NEW-04"):
            reasons.append(f"refusal promoted to PASS {key}")
    return ("REJECT" if reasons else "APPROVE", reasons)


def main() -> int:
    if not os.environ.get("NEXUS_CLAIM_TOKEN"):
        return 2
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if request["mode"] == "judge-rescore":
        decision, reasons = _judge_rescore(request)
        print(json.dumps({"decision": decision, "reviewer": "independent-reviewer",
                          "pid": os.getpid(), "kind": "deterministic", "reasons": reasons}))
        return 0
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
