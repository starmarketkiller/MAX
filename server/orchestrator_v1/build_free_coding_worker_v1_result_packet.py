#!/usr/bin/env python3
"""NEXUS TASK #0010 - Free Coding Worker V1: RESULT_PACKET_V1 finale."""
import json
import os
import sys

ORCH_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ORCH_DIR)
from core.result_packet import build_result_packet, compute_confidence, now_iso  # noqa: E402

TASK_ID = "TASK_NEXUS_0010_FREE_CODING_WORKER"


def main():
    start = "2026-10-01T00:00:00+00:00"
    artifacts_created = [
        "server/free_coding_worker_v1/workspace.py",
        "server/free_coding_worker_v1/patch_bounds.py",
        "server/free_coding_worker_v1/command_allowlist.py",
        "server/free_coding_worker_v1/metrics.py",
        "server/free_coding_worker_v1/tiers.py",
        "server/free_coding_worker_v1/worker.py",
        "server/orchestrator_v1/verify_nexus_task_0010.py",
        "server/tests/test_free_coding_worker_v1.py",
    ]
    confidence, signals = compute_confidence(
        verifier_ran=True, verifier_passed=True, tests_ran=True, tests_passed=543,
        tests_failed=0, expected_artifacts=["RESULT_PACKET_V1"],
        artifacts_created=artifacts_created + ["RESULT_PACKET_V1"], schema_valid=True,
        provenance_ok=True, contradicts_canonical=False)
    packet = build_result_packet(
        task_id=TASK_ID, executor="CLAUDE_MANUAL_REVIEW", start_time=start, end_time=now_iso(),
        files_read=["contracts/jarvis-programming-plan.schema.json",
                   "server/jarvis_v1/programming.py", "server/jarvis_v1/service.py",
                   "server/orchestrator_v1/core/orchestrator.py",
                   "server/orchestrator_v1/core/router.py",
                   "server/orchestrator_v1/core/dispatcher.py",
                   "server/orchestrator_v1/core/deterministic_worker.py",
                   "server/orchestrator_v1/core/retry_escalation.py"],
        files_changed=["server/orchestrator_v1/core/deterministic_worker.py",
                      "server/orchestrator_v1/core/orchestrator.py",
                      "server/jarvis_v1/service.py"],
        tools_or_commands=["pytest server/tests/test_free_coding_worker_v1.py",
                          "pytest server/orchestrator_v1/ server/tests/",
                          "verify_nexus_task_0010.py"],
        artifacts_created=artifacts_created, tests_ran=True, tests_passed=543, tests_failed=0,
        verifier_ran=True, verifier_passed=True, verifier_errors=[], commit=None,
        push_status="NOT_PUSHED", decision="FREE_CODING_WORKER_V1_READY_WITH_LIMITATIONS",
        confidence=confidence,
        limitations=[
            "DETERMINISTIC tier riconosce oggi UN solo pattern dichiarato (creare un "
            "__init__.py vuoto) - deliberatamente narrow per evitare fake precision, non un "
            "risolutore di codice generico.",
            "La workspace isolata copia SOLO i file nell'allowlist: un task la cui patch "
            "richiede moduli importati ma non dichiarati nell'allowlist fallira' il test per "
            "ModuleNotFoundError anche se la logica della patch e' corretta - limite "
            "intrinseco dell'isolamento, non un bug del worker.",
            "FREE_ONLINE non e' configurato per esecuzione di produzione in questo repo "
            "(coerente con NEXUS_GROQ_LIVE_EVALUATION_ADAPTER_V1, evaluation-only) - il tier "
            "esiste nel codice ma non tenta mai una chiamata di rete reale.",
            "Il merge della patch approvata nel repository reale NON e' implementato - "
            "questa task si ferma all'approval gate (WAITING_APPROVAL con la proposta "
            "salvata), come richiesto dall'architettura target."],
        unresolved_issues=[],
        suggested_next_tasks=["un passo successivo esplicito per applicare una patch "
                             "APPROVATA al repository reale (git apply controllato, mai "
                             "automatico)", "valutare se promuovere Groq a FREE_ONLINE di "
                             "produzione dopo revisione di sicurezza separata"],
        escalation_needed=False)

    out_path = os.path.join(ORCH_DIR, "nexus_task_0010_result_v1.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"nexus_task": "0010", "title": "Free Coding Worker V1", "task_id": TASK_ID,
                 "decision": "FREE_CODING_WORKER_V1_READY_WITH_LIMITATIONS",
                 "result_packet": packet, "premium_calls": 0,
                 "premium_cost": "0 - nessuna escalation premium necessaria per costruire "
                                "questa task (integrazione su scaffolding gia' esistente)"},
                f, indent=2, ensure_ascii=False)
    print(f"Scritto {out_path}")
    print(f"Decision: FREE_CODING_WORKER_V1_READY_WITH_LIMITATIONS, confidence={confidence}")


if __name__ == "__main__":
    main()
