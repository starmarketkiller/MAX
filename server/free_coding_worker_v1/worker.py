#!/usr/bin/env python3
"""NEXUS TASK #0010 - Free Coding Worker V1: l'esecutore P0 per
JARVIS_PROGRAMMING_PLAN_V1. Registrato come azione deterministica
('conversational_programming' in deterministic_worker.ACTIONS) cosi' il
Core gestisce gratuitamente approval gate/RESULT_PACKET_V1/escalation -
questo modulo decide SOLO 'chi tenta la patch e come la verifica', non
duplica quella logica.

routing interno: DETERMINISTIC -> LOCAL -> FREE_ONLINE. Se tutti e tre
falliscono, ritorna success=False - il Core classifica e passa la mano al
Provider Connector esistente (CODEX), mai una shell generica, mai un
push/deploy, mai un accesso a secrets, nessun auto-merge se il verifier
(i test allowlisted) non passa."""
import json
import os
import re
import sys

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, MODULE_DIR)
from workspace import IsolatedWorkspace  # noqa: E402
from patch_bounds import check_patch_bounds  # noqa: E402
from command_allowlist import run_allowlisted  # noqa: E402
from metrics import record_metric  # noqa: E402
import tiers  # noqa: E402

RETRY_MAX_ATTEMPTS = 1  # stessa costante/stesso principio di core/retry_escalation.py -
                        # non un parametro che il chiamante puo' alzare

_PROPOSALS_DIR = os.path.join(MODULE_DIR, "runtime_state", "proposals")

_TEST_PATH_PATTERN = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py)$")


def _is_test_path(path):
    return bool(_TEST_PATH_PATTERN.search(path.replace("\\", "/")))


def _save_proposal(task_id, changed, proposals_dir=None):
    proposals_dir = proposals_dir or _PROPOSALS_DIR
    os.makedirs(proposals_dir, exist_ok=True)
    path = os.path.join(proposals_dir, f"{task_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(changed, f, indent=2, ensure_ascii=False)
    return path


def _base_result():
    return {"success": False, "output": None, "errors": [], "files_read": [],
           "files_changed": [], "tools_or_commands": []}


def free_coding_worker(execution_plan, task_id=None, request_class=None,
                       source_message_id=None, conversation_id=None, _source_root=None,
                       _metrics_path=None, _proposals_dir=None, **_ignored):
    """Firma compatibile con deterministic_worker.execute(action, **params) -
    params e' interamente action_params, nessun accesso diretto al
    TASK_MANIFEST_V1 (coerente con l'interfaccia esistente delle altre
    azioni deterministiche)."""
    result = _base_result()
    task_id = task_id or "UNKNOWN_TASK"

    if not isinstance(execution_plan, dict):
        result["errors"].append("execution_plan mancante o non valido - nessun "
                               "JARVIS_PROGRAMMING_PLAN_V1 ricevuto")
        return result

    objective = execution_plan.get("objective") or ""
    allowed_paths = (execution_plan.get("capability_scope") or {}).get("allowed_paths") or []
    if not allowed_paths:
        result["errors"].append("capability_scope.allowed_paths e' vuoto - nessun file "
                               "nell'allowlist, nessuna patch possibile")
        return result

    test_paths = [p for p in allowed_paths if _is_test_path(p)]
    if not test_paths:
        result["errors"].append("nessun file di test nell'allowlist - verifier deterministico "
                               "obbligatorio non disponibile, nessun auto-merge senza verifica")
        return result
    test_cmd = [sys.executable, "-m", "pytest", *test_paths, "-q"]

    result["files_read"] = list(allowed_paths)

    with IsolatedWorkspace(task_id, allowed_paths, source_root=_source_root) as ws:
        original_contents = {p: ws.read(p) for p in allowed_paths}

        det = tiers.try_deterministic(objective, ws)

        changed_paths = None
        tier_used = None
        if det["matched"]:
            test_result = run_allowlisted(test_cmd, cwd=ws.root)
            if test_result["ran"] and test_result["returncode"] == 0:
                changed_paths = det["changed_files"]
                tier_used = "DETERMINISTIC"
            else:
                result["errors"].append(f"DETERMINISTIC: patch applicata ma test falliti - "
                                       f"{test_result['stdout'][-500:]}")

        if changed_paths is None:
            target_paths = allowed_paths
            feedback = None
            for attempt_n in range(1 + RETRY_MAX_ATTEMPTS):
                local = tiers.try_local(objective, ws, target_paths, feedback=feedback)
                if not local["attempted"]:
                    result["errors"].append(f"LOCAL: {local['reason']}")
                    break
                if not local["success"]:
                    result["errors"].append(f"LOCAL (tentativo {attempt_n + 1}): {local['reason']}")
                    continue
                test_result = run_allowlisted(test_cmd, cwd=ws.root)
                if test_result["ran"] and test_result["returncode"] == 0:
                    changed_paths = list(local["changed_files"].keys())
                    tier_used = "LOCAL"
                    break
                feedback = test_result["stdout"][-1000:] or test_result["stderr"][-1000:]
                result["errors"].append(f"LOCAL (tentativo {attempt_n + 1}): patch applicata "
                                       f"ma test falliti - {feedback[-300:]}")

        if changed_paths is None:
            online = tiers.try_free_online(objective, ws, allowed_paths)
            result["errors"].append(f"FREE_ONLINE: {online['reason']}")

        if changed_paths is None:
            # Tutti i tier non-premium hanno fallito o non erano applicabili -
            # il Core classifica e passa la mano al Provider Connector (CODEX).
            return result

        new_contents = {p: ws.read(p) for p in changed_paths}
        changes_for_bounds = {p: (original_contents.get(p, ""), new_contents[p])
                             for p in changed_paths}
        ok, violations, stats = check_patch_bounds(changes_for_bounds)
        if not ok:
            result["errors"].extend(violations)
            return result

        proposal_path = _save_proposal(task_id, new_contents, proposals_dir=_proposals_dir)

    record_metric("PREMIUM_CALLS_AVOIDED", task_id, path=_metrics_path, extra={"tier": tier_used})
    record_metric("FREE_WORKER_TASKS_COMPLETED" if tier_used == "DETERMINISTIC"
                 else "LOCAL_WORKER_TASKS_COMPLETED", task_id, path=_metrics_path,
                 extra={"tier": tier_used})

    result["success"] = True
    result["files_changed"] = changed_paths
    result["tools_or_commands"] = [" ".join(test_cmd), f"tier:{tier_used}"]
    result["output"] = {"tier_used": tier_used, "proposal_path": proposal_path,
                        "patch_stats": stats}
    return result
