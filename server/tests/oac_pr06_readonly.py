"""OAC-011 isolated read-only bridge path. Does not admit the mission or execute owner admission."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


def main():
    out = Path(os.environ.get("OAC_PR06_OUT") or (Path(tempfile.gettempdir()) / "oac_pr06_readonly"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    state.mkdir(exist_ok=True)
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.monotonic()
    from jarvis_v1.minimum import loop, review_bridge
    try:
        review_bridge.prepare_readonly_attempt(1)
        raise SystemExit("PRECLAIM_DONOR_IO_NOT_REFUSED")
    except review_bridge.ReviewRefused as exc:
        if exc.reason not in ("OWNER_ADMISSION_REQUIRED", "LIVE_CLAIM_REQUIRED"):
            raise
    prepared = {"snapshot": {}, "admission_status": review_bridge.prepared_oac011()["admission_status"],
                "receipt": {"attempt": None, "mac": None}}
    refused = loop.accept_native_review(None, {"verdict": "ACCEPT"})
    f2 = review_bridge.f2_readback("OAC-011", 1)
    result = {
        "mission_id": "OAC-011", "attempt": 1,
        "admission_status": prepared["admission_status"],
        "snapshot": prepared["snapshot"],
        "receipt_attempt": prepared["receipt"]["attempt"],
        "receipt_mac": prepared["receipt"]["mac"],
        "review_without_principal": refused,
        "f2_before_review": f2,
        "native_review": loop.native_review_status(),
        "git_write": False, "knowledge_promotion": False, "generated_code_execution": False,
        "owner_admission_executed": False, "premium_calls": 0,
        "kind": "DETERMINISTIC_ISOLATED_PROOF",
        "wall_s": round(time.monotonic() - t0, 3),
    }
    path = out / "readonly_report.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    reread = json.loads(path.read_text(encoding="utf-8"))
    ok = (prepared["admission_status"] == "PREPARED_NOT_ADMITTED" and not refused["accepted"]
          and not f2.get("accepted") and reread["receipt_attempt"] == 1
          and result["native_review"]["gate"] == "CLOSED")
    print(json.dumps(result, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
