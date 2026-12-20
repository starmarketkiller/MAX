"""Mutation testing for MINIMUM-AUTONOMY-02 P0 guards. Each mutant deletes or inverts ONE guard in place, runs the
targeted test classes, and restores the original bytes (finally + verification). A mutant is KILLED when tests fail."""
import json, subprocess, sys, time
from pathlib import Path
SERVER = Path(__file__).resolve().parents[2] / "server"
PKG = SERVER / "jarvis_v1" / "minimum"
T2 = "tests.test_minimum_autonomy_02."
M = [
 ("receipts.py", 'if not hmac.compare_digest(good, receipt["mac"]):', "if False:", "TestReceipts"),
 ("receipts.py", 'if not isinstance(receipt, dict) or set(receipt) != set(FIELDS) | {"mac"}:', "if not isinstance(receipt, dict):", "TestReceipts"),
 ("receipts.py", '    if not _is_hex64(receipt.get("mac")):\n        raise ReceiptRejected("MAC_FORMAT")', '    pass', "TestReceipts"),
 ("receipts.py", '            raise ReceiptRejected("DIGEST_FORMAT:" + k)', '            pass', "TestReceipts"),
 ("receipts.py", 'if type(receipt.get("attempt")) is not int or receipt["attempt"] < 1:', 'if False:', "TestReceipts"),
 ("receipts.py", '        if receipt[k] != v:\n            raise ReceiptRejected("MISMATCH:" + k)', '        pass', "TestReceipts"),
 ("receipts.py", '        if k not in FIELDS:\n            raise ReceiptRejected("EXPECTED_UNKNOWN_FIELD:" + k)', '        pass', "TestReceipts"),
 ("receipts.py", '    if body["author"] == body["reviewer"]:\n        raise ReceiptRejected("SELF_APPROVAL")', '    pass', "TestReceipts"),
 ("receipts.py", '    if body["review_verdict"] != "APPROVE":\n        raise ReceiptRejected("NOT_APPROVED")', '    pass', "TestReceipts"),
 ("receipts.py", '    if len(k) != 32:\n        raise ReceiptRejected("KEY_INVALID")', '    pass', "TestReceipts"),
 ("integrity.py", 'if not isinstance(tid, str) or not TASK_RE.fullmatch(tid):', 'if False:', "TestAdmission"),
 ("integrity.py", 'if record.get("action") not in ALLOWED_ACTIONS:', 'if False:', "TestAdmission"),
 ("integrity.py", 'if not isinstance(token, str) or not token:', 'if False:', "TestAdmission"),
 ("integrity.py", 'if claim.get("token") != token:', 'if False:', "TestAdmission"),
 ("integrity.py", 'if datetime.fromisoformat(claim["lease_expires_at"]) <= datetime.now(timezone.utc):\n            raise AdmissionRefused("CLAIM_EXPIRED")', 'pass', "TestAdmission"),
 ("integrity.py", 'if man.get("premium_allowed") is not False:', 'if False:', "TestAdmission"),
 ("integrity.py", 'if not params.get("approved_by") and record.get("proposal_state") != "APPROVED":', 'if False:', "TestAdmission"),
 ("integrity.py", 'if not isinstance(expected, str) or len(expected) != 64:', 'if False:', "TestAdmission"),
 ("integrity.py", 'if approval_digest(man, mission) != expected:', 'if False:', "TestAdmission"),
 ("integrity.py", '    if stop_requested:\n        raise AdmissionRefused("STOP_PRESENT")', '    pass', "TestAdmission"),
 ("integrity.py", 'if claim and not expired and not (holder_pid and process_state(holder_pid) == DEAD):', 'if False:', "TestClaims"),
 ("oracle.py", '        if o.get("r") != exp:', '        if o.get("r", {}).get("v") != exp.get("v"):', "TestOracleCompare"),
 ("oracle.py", '        if o.get("mutated") and not c.get("may_mutate"):', '        if False:', "TestOracleCompare"),
 ("oracle.py", '            if o.get("ok") is not False or o.get("exc") != c["raises"]:', '            if False:', "TestOracleCompare"),
 ("oracle.py", '    if not isinstance(observed, list) or len(observed) != len(cases):', '    if not isinstance(observed, list):', "TestOracleCompare"),
 ("oracle.py", '        return {"t": "dict", "v": sorted([[_enc(k), _enc(x)] for k, x in v.items()], key=lambda kv: json.dumps(kv[0], sort_keys=True))}', '        return {"t": "dict", "v": [[_enc(k), _enc(x)] for k, x in v.items()]}', "TestOracleCompare"),
 ("oracle.py", '    snap = json.dumps(case.get("args", []))', '    snap = json.dumps(case.get("args", []), sort_keys=True)', "TestOracleCompare"),
 ("loop.py", '            queue().assert_claim(cp.data["task_id"], token)                # fencing: our claim must still be the record\'s claim', '            pass', "TestConcurrentIntegration"),
 ("loop.py", '        with integrity.integration_lock(REPO_ROOT):                       # one integrator at a time, across processes', '        if True:', "TestConcurrentIntegration"),
 ("mobile_server.py", 'from . import agents, auth, common, knowledge, loop, messages, pcstatus', 'from . import agents, auth, common, knowledge, loop, messages, pcstatus\nfrom .generated import chat_text as _x', "TestMobileIsolation"),
 ("confine.py", '        if il.process_state(rec.get("pid")) != il.DEAD:\n            continue', '        pass', "TestSandboxRecovery"),
 ("agents.py", '        if th.is_alive() and common.stop_requested():', '        if False:', "TestStopDuringInference"),
]
res = []
for f, old, new, cls in M:
    p = PKG / f
    orig = p.read_bytes()
    text = orig.decode("utf-8")
    if text.count(old) != 1:
        res.append({"file": f, "test": cls, "status": "NOT_APPLICABLE", "count": text.count(old)})
        continue
    try:
        p.write_text(text.replace(old, new), encoding="utf-8")
        t0 = time.time()
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", "unittest", T2 + cls], cwd=str(SERVER), capture_output=True, text=True, timeout=600)
        killed = r.returncode != 0
        res.append({"file": f, "test": cls, "mutant": new.strip()[:60], "status": "KILLED" if killed else "SURVIVED", "s": round(time.time() - t0, 1)})
    finally:
        p.write_bytes(orig)
        assert p.read_bytes() == orig
    print(json.dumps(res[-1]), flush=True)
summary = {"total": len(res), "killed": sum(r["status"] == "KILLED" for r in res), "survived": [r for r in res if r["status"] == "SURVIVED"],
           "not_applicable": [r for r in res if r["status"] == "NOT_APPLICABLE"]}
print("SUMMARY " + json.dumps(summary))
out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
if out:
    out.write_text(json.dumps({"results": res, "summary": summary}, indent=1), encoding="utf-8")
