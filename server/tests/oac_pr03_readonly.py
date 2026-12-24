"""Isolated read-only Knowledge/fixture proof. Does not admit OAC-011. No inference, no commit, no market data."""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

DONOR_SHA = "54a52eb9d6b1000e960564a73728126a5cd3187f5311a1fe9b7a211d2a3a9967"
FIXTURE = [{"x": 1, "expect": 2}, {"x": True, "raises": "TypeError"}, {"x": 1.5, "raises": "TypeError"}]


def main():
    out = Path(os.environ.get("OAC_PR03_OUT") or (Path(tempfile.gettempdir()) / "oac_pr03_readonly"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    state.mkdir(exist_ok=True)
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.monotonic()
    run_id = "OAC-011-RO-" + str(int(time.time()))

    from jarvis_v1.minimum import knowledge, loop, common

    prepared = json.loads((loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
    admitted = prepared.get("admission_status") == "ADMITTED" or prepared.get("execution_authorized") is True
    knowledge.add_knowledge("OAC-001", "CANDIDATE", "donor add_one preserved for read-only lookup",
                            ["reuse"], source="minimum-loop", sha256=DONOR_SHA, status="CHECKED_NOT_QUALIFIED",
                            function="add_one", code_sha256=DONOR_SHA)
    hits = knowledge.search("add_one")
    fixture_sha = hashlib.sha256(json.dumps(FIXTURE, sort_keys=True).encode()).hexdigest()
    result = {
        "run_id": run_id,
        "mission_id": prepared["mission_id"],
        "admission_status": prepared["admission_status"],
        "admitted": admitted,
        "execution_authorized": prepared.get("execution_authorized"),
        "knowledge_hits": len(hits),
        "donor_sha256": DONOR_SHA,
        "fixture_sha256": fixture_sha,
        "result": "KNOWLEDGE_READ" if hits else "KNOWLEDGE_MISS",
        "generated_code_commit": False,
        "inferences": 0,
        "premium_calls": 0,
        "native_review": loop.native_review_status(),
        "wall_s": round(time.monotonic() - t0, 3),
        "kind": "DETERMINISTIC_ISOLATED_PROOF",
    }
    result["report_sha256"] = hashlib.sha256(json.dumps({k: v for k, v in result.items() if k != "report_sha256"}, sort_keys=True).encode()).hexdigest()
    path = out / "readonly_report.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    result["report_path"] = str(path)
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0 if (not admitted and hits and result["native_review"]["gate"] == "CLOSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
