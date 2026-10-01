#!/usr/bin/env python3
"""Verifica INDIPENDENTE di NEXUS TASK #0010 (Free Coding Worker V1) - non
si fida del self-report: riesegue un flusso DETERMINISTIC reale end-to-end,
conferma che il repository reale non viene mai toccato, che un comando non
in allowlist viene rifiutato, che il routing TIER0 bypassa il capability
match, che un fallimento verificato escala a TIER4_CODEX (mai un dead-end
MANUAL_REVIEW), e rilancia la regressione completa. Fail-closed."""
import json
import os
import subprocess
import sys
import tempfile

ORCH_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(ORCH_DIR, "..", ".."))
FCW_DIR = os.path.join(ROOT, "server", "free_coding_worker_v1")

sys.path.insert(0, ORCH_DIR)
sys.path.insert(0, FCW_DIR)


def verify():
    errors = []
    from core.deterministic_worker import ACTIONS
    from core.orchestrator import Orchestrator
    from worker import free_coding_worker

    if "conversational_programming" not in ACTIONS:
        errors.append("'conversational_programming' non registrata in "
                     "deterministic_worker.ACTIONS")
        print("VERIFY FAILED:", errors)
        return False

    with tempfile.TemporaryDirectory() as tmp:
        fake_repo = os.path.join(tmp, "fake_repo")
        os.makedirs(os.path.join(fake_repo, "pkg"), exist_ok=True)
        with open(os.path.join(fake_repo, "pkg", "test_pkg.py"), "w", encoding="utf-8") as f:
            f.write("import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\n"
                   "def test_pkg_importable():\n    import pkg\n")

        metrics_path = os.path.join(tmp, "metrics.jsonl")
        proposals_dir = os.path.join(tmp, "proposals")
        plan = {
            "schema_version": 1, "intent": "PATCH",
            "objective": "crea un file __init__.py vuoto in pkg", "reference": {"task_id": None,
            "resolution": "NONE"}, "policy_flags": ["NO_PUSH", "NO_DEPLOY"],
            "capability_scope": {"repository": "starmarketkiller/MAX",
                                "allowed_operations": ["READ", "PATCH_WORKSPACE", "TEST"],
                                "denied_operations": ["PUSH", "DEPLOY"],
                                "allowed_paths": ["pkg/__init__.py", "pkg/test_pkg.py"]},
            "stages": [], "routing_order": ["DETERMINISTIC", "LOCAL", "FREE_ONLINE", "CODEX"],
            "approval_required": "REVIEW_REQUIRED",
            "provenance": {"source": "JARVIS_MESSAGE_V1", "derived": True},
        }
        result = free_coding_worker(execution_plan=plan, task_id="VERIFY_TASK",
                                   _source_root=fake_repo, _metrics_path=metrics_path,
                                   _proposals_dir=proposals_dir)
        if not result["success"]:
            errors.append(f"worker DETERMINISTIC end-to-end atteso successo, trovato "
                         f"fallimento: {result['errors']}")
        if os.path.isfile(os.path.join(fake_repo, "pkg", "__init__.py")):
            errors.append("il repository reale (fake) e' stato scritto - violazione del "
                         "principio 'mai scrivere il repo reale senza approval'")
        proposal_file = os.path.join(proposals_dir, "VERIFY_TASK.json")
        if not os.path.isfile(proposal_file):
            errors.append("nessun file di proposta salvato per il task completato")

        # Comando non in allowlist deve essere rifiutato, mai eseguito.
        from command_allowlist import run_allowlisted
        rejected = run_allowlisted(["bash", "-c", "echo pwned"], cwd=tmp)
        if rejected["ran"]:
            errors.append("un comando fuori allowlist e' stato eseguito")

        # Routing: l'azione deve andare a TIER0 bypassando il capability match.
        from core.router import route
        fake_manifest = {"task_id": "TASK_ROUTE_CHECK", "task_type": "CODE",
                        "work_type": "complex_code", "scientific_risk": "LOW",
                        "code_risk": "HIGH", "financial_risk": "NONE",
                        "required_capabilities": ["complex_code_change"],
                        "estimated_complexity": "MEDIUM"}
        decision = route({"manifest": fake_manifest, "action": "conversational_programming"})
        if decision.tier != "TIER0_DETERMINISTIC":
            errors.append(f"routing atteso TIER0_DETERMINISTIC, trovato {decision.tier}")

        # Fallimento verificato (nessun test nell'allowlist) deve escalare a TIER4_CODEX,
        # mai un dead-end MANUAL_REVIEW per mancanza di un LocalTaskHandler.
        orch = Orchestrator(queue_path=os.path.join(tmp, "q.json"),
                           ledger_path=os.path.join(tmp, "l.jsonl"))
        fail_plan = {**plan, "capability_scope": {**plan["capability_scope"],
                                                 "allowed_paths": ["pkg/a.py"]}}
        full_manifest = {**fake_manifest, "task_id": "TASK_FAIL_CHECK", "title": "t",
                        "objective": "t", "priority": "NORMAL", "risk_level": "A1",
                        "deterministic_tools_available": False, "repo_scope": "t",
                        "files_allowed": ["pkg/a.py"], "files_forbidden": [], "dependencies": [],
                        "blockers": [], "expected_artifacts": ["RESULT_PACKET_V1"],
                        "success_criteria": ["ok"], "verifier": "independent_review",
                        "estimated_runtime": "durable", "premium_allowed": True,
                        "preferred_executor": "TIER1_LOCAL_CHEAP",
                        "fallback_executors": ["TIER4_CODEX"], "approval_required": "REVIEW_REQUIRED",
                        "created_by": "verify", "created_at": "2026-10-01T00:00:00Z",
                        "tenant_id": "tenant-1", "account_scope_id": None}
        orch.submit(full_manifest, action="conversational_programming",
                   action_params={"execution_plan": fail_plan, "task_id": "TASK_FAIL_CHECK"})
        rec = orch.process_task("TASK_FAIL_CHECK")
        if rec["state"] != "ESCALATION_REQUIRED" or rec.get("escalation", {}).get("target") != "TIER4_CODEX":
            errors.append(f"atteso ESCALATION_REQUIRED->TIER4_CODEX su fallimento verificato, "
                         f"trovato state={rec['state']}, escalation={rec.get('escalation')}")

    with tempfile.TemporaryDirectory() as basetemp:
        proc = subprocess.run([sys.executable, "-m", "pytest",
                              "server/tests/test_free_coding_worker_v1.py", "-q",
                              f"--basetemp={basetemp}"],
                             capture_output=True, text=True, cwd=ROOT, timeout=120)
    if proc.returncode != 0:
        errors.append(f"test_free_coding_worker_v1.py non passa: {proc.stdout[-1500:]}")

    with tempfile.TemporaryDirectory() as basetemp2:
        proc_full = subprocess.run([sys.executable, "-m", "pytest", "server/orchestrator_v1/",
                                   "server/tests/", "-q", f"--basetemp={basetemp2}"],
                                  capture_output=True, text=True, cwd=ROOT, timeout=300)
    if proc_full.returncode != 0:
        errors.append(f"regressione completa non passa: {proc_full.stdout[-2000:]}")

    if not errors:
        print("VERIFY PASSED - NEXUS TASK #0010 coerente (DETERMINISTIC tier end-to-end "
             "verificato, repo reale mai scritto, comando fuori allowlist rifiutato, routing "
             "TIER0 bypassa il capability match, fallimento verificato escala a TIER4_CODEX "
             "(mai MANUAL_REVIEW), regressione completa PASS)")
        return True
    print("VERIFY FAILED:")
    for e in errors:
        print(f"  - {e}")
    return False


if __name__ == "__main__":
    ok = verify()
    sys.exit(0 if ok else 1)
