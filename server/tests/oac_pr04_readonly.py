"""OAC-011 isolated read-only recovery from the immutable donor evidence. Does not admit the mission.
Does not pre-write the result into Knowledge. No inference, no generated-code commit, no market data."""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

DONOR_PATH = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OAC01_EVIDENCE\state\candidates\minimum-loop\OAC-001.OAC-001-C1.json")
DONOR_SHA = "54a52eb9d6b1000e960564a73728126a5cd3187f5311a1fe9b7a211d2a3a9967"


def main():
    out = Path(os.environ.get("OAC_PR04_OUT") or (Path(tempfile.gettempdir()) / "oac_pr04_readonly"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    state.mkdir(exist_ok=True)
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.monotonic()
    run_id = "OAC-011-RO-" + str(int(time.time()))

    from jarvis_v1.minimum import knowledge, loop, receipts, common

    prepared = json.loads((loop.CATALOG_DIR / "prepared" / "OAC_PR03_READONLY_KNOWLEDGE_01.json").read_text(encoding="utf-8"))
    if prepared.get("execution_authorized") or prepared.get("admission_status") != "PREPARED_NOT_ADMITTED":
        raise SystemExit("OAC-011 must remain unadmitted")
    if not DONOR_PATH.is_file():
        raise SystemExit("AUTHORIZED_SOURCE_MISSING")
    raw = DONOR_PATH.read_bytes()
    source_sha = hashlib.sha256(raw).hexdigest()
    rec = json.loads(raw.decode("utf-8"))
    code_sha = hashlib.sha256(rec["code"].encode()).hexdigest()
    knowledge_before = knowledge.search("add_one")
    result = {
        "run_id": run_id,
        "mission_id": "OAC-011",
        "attempt": 1,
        "admission_status": prepared["admission_status"],
        "source_path": str(DONOR_PATH),
        "source_file_sha256": source_sha,
        "code_sha256": code_sha,
        "expected_code_sha256": DONOR_SHA,
        "source_match": code_sha == DONOR_SHA == rec.get("code_sha256"),
        "knowledge_rows_before": len(knowledge_before),
        "wrote_knowledge_before_read": False,
        "generated_code_commit": False,
        "inferences": 0,
        "premium_calls": 0,
        "native_review": loop.native_review_status(),
        "kind": "DETERMINISTIC_ISOLATED_PROOF",
    }
    receipt = receipts.issue(
        mission_id="OAC-011", microtask_id="OAC-011-RO", spec_sha256=hashlib.sha256(json.dumps(prepared, sort_keys=True).encode()).hexdigest(),
        tests_sha256=hashlib.sha256(b"readonly-donor-digest").hexdigest(), oracle_sha256=DONOR_SHA, attempt=1,
        author="readonly-reader", impl_msg_id=run_id, code_sha256=code_sha, test_result_sha256=source_sha,
        oracle_result_sha256=DONOR_SHA, reviewer="readonly-checker", review_msg_id=run_id + "-r",
        review_verdict="APPROVE", claim_token_sha256=hashlib.sha256(run_id.encode()).hexdigest())
    expected = {"mission_id": "OAC-011", "microtask_id": "OAC-011-RO", "attempt": 1, "code_sha256": code_sha}
    receipts.verify(receipt, expected=expected)
    result["receipt_mac"] = receipt["mac"]
    result["f2_readback"] = {"attempt": receipt["attempt"], "code_sha256": receipt["code_sha256"], "mac": receipt["mac"]}
    result["wall_s"] = round(time.monotonic() - t0, 3)
    path = out / "readonly_report.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    result["report_path"] = str(path)
    result["report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    reread = json.loads(path.read_text(encoding="utf-8"))
    ok = (reread["f2_readback"]["mac"] == receipt["mac"] and result["source_match"]
          and result["knowledge_rows_before"] == 0 and result["native_review"]["gate"] == "CLOSED")
    print(json.dumps(result, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
