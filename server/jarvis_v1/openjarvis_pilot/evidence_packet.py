"""Trusted fixture result projection, not a queue transition or independent attestation."""
import hashlib
from pathlib import Path
from orchestrator_v1.core.result_packet import build_result_packet,now_iso

def fixture_packet(*,task_id,root,delegation_id,payload,result,start):
    root=Path(root)
    dest=root/"result.txt"
    marker=root/("consumed-"+delegation_id)
    results=list(getattr(result,"tool_results",[]))
    try:
        with dest.open("rb") as f:actual=f.read(257)
        matching=actual==payload
    except OSError:matching=False
    try:reserved=marker.read_bytes()==b"RESERVED_NO_REPLAY"
    except OSError:reserved=False
    ok=(len(results)==1 and results[0].tool_name=="nexus_fixture" and results[0].success is True and matching and reserved)
    return build_result_packet(task_id=task_id,executor="openjarvis_fixture",start_time=start,end_time=now_iso(),
        files_read=[],files_changed=[],tools_or_commands=["nexus_fixture"] if results else [],
        artifacts_created=["result.txt"] if ok else [],tests_ran=False,tests_passed=0,tests_failed=0,
        verifier_ran=False,verifier_passed=False,verifier_errors=[],commit=None,push_status="NOT_APPLICABLE",
        decision="FIXTURE_EFFECT_OBSERVED" if ok else "RECONCILIATION_REQUIRED",confidence="UNKNOWN",
        limitations=["Trusted isolated root; no independent attestation or execution authority."],
        unresolved_issues=[] if ok else ["Effect not confirmed; do not retry automatically."],
        suggested_next_tasks=["Independent review"],escalation_needed=False)
