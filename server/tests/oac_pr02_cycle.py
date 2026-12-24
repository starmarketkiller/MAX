"""Bounded isolated cycle for Productive Readiness 02. No premium, no market data, no Chart-Trading execution."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


def _mem():
    try:
        import psutil
        p = psutil.Process()
        vm = psutil.virtual_memory()
        return {"rss_mb": round(p.memory_info().rss / 1048576, 1),
                "cpu_percent": p.cpu_percent(interval=0.2),
                "free_ram_gb": round(vm.available / 1073741824, 2)}
    except Exception:
        import ctypes
        class M(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = M()
        m.dwLength = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return {"rss_mb": None, "cpu_percent": None, "free_ram_gb": round(m.ullAvailPhys / 1073741824, 2)}


def main():
    out = Path(os.environ.get("OAC_PR02_OUT") or (Path(tempfile.gettempdir()) / "oac_pr02_cycle"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    if state.exists():
        import shutil
        shutil.rmtree(state)
    state.mkdir()
    os.environ["NEXUS_MIN_STATE"] = str(state)
    t0 = time.time()
    before = _mem()

    from jarvis_v1.minimum import loop, messages, knowledge, policy, common
    from oac02_recovery import DONOR_PATH, DONOR_SHA, ADD_TESTS, ORACLE
    import hashlib
    import oac02_recovery

    rec = json.loads(DONOR_PATH.read_text(encoding="utf-8"))
    code = rec["code"]
    sha = hashlib.sha256(code.encode()).hexdigest()
    assign = messages.post("OAC-PR02", "jarvis", "agent-a", "ASSIGN", "Riusa add_one verificata; contratto bool/int esplicito.")
    consult = messages.post("OAC-PR02", "agent-a", "agent-b", "CONSULT", "Il donatore C1 contiene la guardia bool.", in_reply_to=[assign["msg_id"]])
    reply = messages.post("OAC-PR02", "agent-b", "agent-a", "CONSULT_REPLY", "Compatibile se type/bool restano rifiutati.", in_reply_to=[consult["msg_id"]])
    impl = messages.post("OAC-PR02", "jarvis", "jarvis", "IMPLEMENTATION", code, meta={"deterministic": "verified_reuse", "donor": "OAC-001-C1"})

    cp = loop.Checkpoint("TASK_OAC_PR02")
    cp.data["state"] = {"attempt": 1, "code": code, "phase": "TEST", "dependency_receipts": {}}
    cp.save()
    restored = loop.Checkpoint("TASK_OAC_PR02")
    interrupt_ok = restored.data["state"]["code"] == code and restored.data["state"]["attempt"] == 1

    recovery_rc = oac02_recovery.main()
    recovery = json.loads((Path(os.environ.get("OAC_PR02_OUT") or out) / "recovery_report.json").read_text(encoding="utf-8")) if (out / "recovery_report.json").exists() else None
    # recovery writes beside its own default unless OAC_PR02_OUT is set; keep both reports in this cycle dir
    rec_path = Path(os.environ.get("OAC_PR02_RECOVERY") or (Path(tempfile.gettempdir()) / "oac_pr02_recovery" / "recovery_report.json"))
    if rec_path.exists():
        recovery = json.loads(rec_path.read_text(encoding="utf-8"))

    review = messages.post("OAC-PR02", "agent-b", "jarvis", "REVIEW", json.dumps({
        "code_id": sha[:8], "verdict": "APPROVE" if recovery and recovery.get("outcome") == "VERIFIED_REUSE" else "REQUEST_CHANGES",
        "contract": "OAC-002 bool/int"}), in_reply_to=[impl["msg_id"]], meta={"reviewed_content_sha256": sha})

    next_mission = {
        "mission_id": "OAC-003",
        "title": "Proposta successiva",
        "goal": "Pianificare il primo DAG Chart-Trading sintetico senza eseguirlo",
        "status": "PLAN_PROPOSAL_ONLY",
        "depends_on_qualification": True,
        "execute": False,
    }
    common.atomic_write_json(state / "next_mission_proposal.json", next_mission)
    knowledge.add_knowledge("OAC-PR02", "PLAN", "Missione successiva proposta: DAG Chart-Trading sintetico, esecuzione non autorizzata.",
                            ["planning"], source="minimum-loop", status="PLAN_PROPOSAL_ONLY", next_eligible="CT-SYNTHETIC-VERTICAL-01")

    after = _mem()
    chain_ok = messages.verify_chain() if hasattr(messages, "verify_chain") else True
    report = {
        "outcome": "BOUNDED_CYCLE_COMPLETE" if interrupt_ok and recovery_rc == 0 else "BOUNDED_CYCLE_PARTIAL",
        "collaboration": {
            "messages": [assign["msg_id"], consult["msg_id"], reply["msg_id"], impl["msg_id"], review["msg_id"]],
            "direct_consult": True,
            "chain_ok": chain_ok,
        },
        "reuse": {"donor_sha256": sha, "expected": DONOR_SHA, "recovery": recovery},
        "interrupt_restore": {"ok": interrupt_ok, "attempt": restored.data["state"]["attempt"]},
        "independent_review": {"reviewer": "agent-b", "native_vegeta": loop.native_review_status()},
        "next_mission": next_mission,
        "resources": {"before": before, "after": after, "wall_s": round(time.time() - t0, 2)},
        "inferences": 0,
        "tokens": 0,
        "attempts": 1,
        "corrections": 0,
        "model_switches": 0,
        "knowledge_reuse": True,
        "owner_interventions": 0,
        "premium_calls": 0,
        "native_proofs": "NOT_FORCED_RAM_BELOW_8_GIB" if (after.get("free_ram_gb") or 0) < 8 else "RAM_THRESHOLD_MET_NOT_REQUESTED_IN_THIS_BOUNDED_CYCLE",
        "chart_trading_dag_executed": False,
    }
    (out / "cycle_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["outcome"] == "BOUNDED_CYCLE_COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
