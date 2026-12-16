"""B01 — Jarvis execution boundary.

Static checks only. This module does not import Jarvis, does not open a
socket, and does not start a service. Rollback: delete this file and
server/tests/fixtures/b01_jarvis_execution_boundary/.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

B01_TEST_VERSION = "b01.2"
FORBIDDEN_DIRECT = frozenset({"OrderSend", "NXS_OpenTrade", "NXS_DoBuy", "NXS_DoSell"})

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "server" / "jarvis_v1"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "b01_jarvis_execution_boundary"
ALLOWED_FIXTURE = FIXTURES / "allowed_mention.py"
FORBIDDEN_FIXTURE = FIXTURES / "forbidden_call.py"

# One row per edge the package scanner can emit. A new edge fails the test
# until someone reclassifies it. Absence of a listed edge fails it too.
# verdict is never SAFE: these rows are static observations.
PACKAGE_EDGES = {
    "awareness/skills.py:http_call": "GET fisso a http://127.0.0.1:8765/v1/jarvis/health. Il processo su quella porta non è eseguito qui.",
    "awareness/skills.py:inference_gateway_path_literal": "Il percorso /v1/jarvis/health è letterale. Non dimostra cosa risponde il gateway.",
    "awareness/skills.py:urllib_import": "urllib è importato dentro probe_gateway, non a livello di modulo.",
    "configure_telegram_webhook.py:http_call": "Client HTTP verso l'host Telegram, usato dallo script di webhook.",
    "configure_telegram_webhook.py:telegram_host_literal": "Host letterale api.telegram.org.",
    "configure_telegram_webhook.py:urllib_import": "urllib.request importato dallo script di webhook.",
    "floor_workflow.py:external_skill_import": "Importa verify_agency_output e, più sotto, pipeline e store_integration da business_units.ai_fashion_agency.",
    "floor_workflow.py:local_handler_registration": "FloorWorkflowCoordinator registra FloorWorkflowHandler con orchestrator.register_local_handler.",
    "floor_workflow.py:orchestrator_import": "Import locali di VerifyResult e ApplyResult da orchestrator_v1.core.orchestrator.",
    "floor_workflow.py:queue_submit_call": "Chiama orchestrator.submit e orchestrator.submit_idempotent.",
    "free_coding_worker.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult da core.orchestrator.",
    "free_coding_worker.py:subprocess_import": "Il runner di default è subprocess.run. shell=False è visibile sulla chiamata; l'allowlist non è stata eseguita.",
    "local_bounded_task_handler.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. Il fatto che questo modulo non nomini una funzione MQL5 non chiude il percorso della coda.",
    "cursor_cli_adapter.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. L'adapter offline non sostituisce la coda.",
    "cursor_cli_adapter.py:subprocess_import": "subprocess è importato per avviare solo l'eseguibile finto, con argv separati.",
    "cursor_cli_adapter.py:subprocess_run_call": "subprocess.run parte solo dopo il rifiuto del CLI reale e degli argomenti non autorizzati. shell resta false.",
    "engineering_inventory.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. La skill legge solo l'allowlist e registra il risultato sulla coda esistente.",
    "engineering_department.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. Il manager affida i tre step al runner già presente e non apre un'altra coda.",
    "engineering_specialist.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. Lo specialista usa il runner del reparto e non apre un'altra coda.",
    "engineering_specialist.py:local_model_import": "Importa call_local_model. L'unica invocazione è la revisione della fixture, con ensure_single_resident disattivato.",
    "mission_inventory_handler.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. Il risultato di inventario è una fixture: il modulo non legge il repository.",
    "mission_sequence_runner.py:local_handler_registration": "register_local_handler collega l'handler del runner. Senza un handler iniettato resta il simulatore mission_sequence_offline.",
    "mission_sequence_runner.py:orchestrator_import": "Importa ApplyResult, LocalTaskHandler e VerifyResult. Il runner usa l'orchestratore esistente e non lo sostituisce.",
    "mission_sequence_runner.py:queue_submit_call": "submit_idempotent crea i task della sequenza sulla coda già persistente.",
    "plan_execution.py:queue_submit_call": "submit_idempotent mette la consultazione del piano sulla coda esistente. Questa scansione non la esegue.",
    "local_operations.py:external_skill_import": "Importa funzioni di proiezione da business_units.revenue e business_units.ai_fashion_agency.projection.",
    "local_operations.py:skill_registry_class": "SkillRegistry elenca skill e tool richiesti. Il modulo non contiene una chiamata che esegua quei tool.",
    "ministral_chat.py:http_call": "POST verso JARVIS_MINISTRAL_GATEWAY_URL + /v1/jarvis/chat. L'host arriva dall'ambiente.",
    "ministral_chat.py:inference_gateway_path_literal": "Il suffisso /v1/jarvis/chat è letterale. L'host no.",
    "ministral_chat.py:urllib_import": "urllib.request importato dal client di chat.",
    "ministral_router.py:http_call": "POST verso JARVIS_MINISTRAL_GATEWAY_URL + /v1/jarvis/interpret. L'host arriva dall'ambiente.",
    "ministral_router.py:inference_gateway_path_literal": "Il suffisso /v1/jarvis/interpret è letterale. L'host no.",
    "ministral_router.py:urllib_import": "urllib.request importato dal router.",
    "multi_stage_executor.py:local_bridge_key_literal": "getattr(orchestrator, 'local_bridge') e, se il bridge risponde, can_execute prima di riaccodare un child.",
    "multi_stage_executor.py:queue_submit_call": "Sottomette child task con orchestrator.submit.",
    "service.py:capability_registry_import": "Importa load_registry da core.capability. L'uso è di lettura del registro capacità.",
    "service.py:dispatcher_key_literal": "La proiezione di stato ha la chiave dispatcher. Il provider è iniettato da fuori.",
    "service.py:dispatcher_status_attribute": "dispatcher_status_provider è un callback di sola lettura attaccato da set_dispatcher_status_provider.",
    "service.py:local_handler_registration": "register_local_handler collega FreeCodingWorkerHandler, BoundedLocalTaskHandler, MissionInventoryHandler e CursorCliOfflineHandler all'orchestratore.",
    "service.py:local_model_import": "Importa call_local_model e is_ollama_reachable. Questa task non chiama Ollama.",
    "service.py:orchestrator_import": "Costruisce Orchestrator e gli affida la coda.",
    "service.py:queue_submit_call": "orchestrator.submit è il punto in cui un intento diventa un task in coda.",
    "service.py:review_matrix_import": "classify_work_type può produrre trading_critical; get_matrix_entry legge la policy di review.",
    "service.py:trading_critical_literal": "La stringa trading_critical è un work_type di review, non una funzione di ordine.",
    "task_result_view.py:local_bridge_key_literal": "Legge il campo local_bridge da un record già prodotto, per mostrarlo.",
    "telegram_adapter.py:dispatcher_key_literal": "Mostra details['dispatcher'] in un riepilogo. Non avvia il dispatcher.",
    "telegram_adapter.py:http_call": "Chiamate HTTP verso api.telegram.org.",
    "telegram_adapter.py:telegram_host_literal": "Host letterale api.telegram.org.",
    "telegram_adapter.py:urllib_import": "urllib.request importato dall'adapter Telegram.",
}

# MASTER_UNIFICATION_UNCLASSIFIED: archi indiretti introdotti dai moduli Jarvis integrati; classificati NOT_VERIFIED per decisione dell'OWNER (nessuna evidenza attribuita).
PACKAGE_EDGES.update({
    'augmented_mission.py:http_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'augmented_mission.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'augmented_mission.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'augmented_mission.py:urllib_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'awareness/skills.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'awareness/skills.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'coding_mission.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'coding_mission.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'coding_mission.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'coding_mission.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'desk_knowledge/proposals.py:dispatcher_key_literal': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'desktop/stream_client.py:inference_gateway_path_literal': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'desktop/worktrees.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'desktop/worktrees.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'dispatch/desktop_adapter.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'inference_gateway_client.py:http_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'inference_gateway_client.py:inference_gateway_path_literal': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'inference_gateway_client.py:urllib_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:http_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'multi_agent_workflow.py:urllib_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'one_request.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'one_request.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'one_request.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'one_request.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'operational_cycle.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'operational_cycle.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'performance/readonly_status_loopback.py:inference_gateway_path_literal': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'performance/readonly_status_loopback.py:urllib_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'performance/temp_stream_gateway.py:inference_gateway_path_literal': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'reviewer_executor.py:subprocess_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'reviewer_executor.py:subprocess_run_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'sector_workflows.py:external_skill_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'sector_workflows.py:local_handler_registration': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'sector_workflows.py:orchestrator_import': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
    'sector_workflows.py:queue_submit_call': "Arco indiretto rilevato dopo l'integrazione MASTER-UNIFICATION-01, non presente nell'inventario originale. NOT_VERIFIED: nessuna evidenza di contenimento o di assenza di percorso verso l'esecuzione.",
})

# AO05-AO08_EDGES (ricomposizione 01): archi nuovi rilevati sul candidato comune, tutti NOT_VERIFIED (nessuna evidenza attribuita).
AO05_AO08_EDGES = ['cognitive_window.py:local_model_import', 'cognitive_window.py:subprocess_import', 'cognitive_window.py:subprocess_run_call', 'isolated_candidate.py:subprocess_import', 'isolated_candidate.py:subprocess_run_call', 'local_cognitive.py:orchestrator_import', 'nexus60_continuity.py:subprocess_import', 'nexus60_continuity.py:subprocess_run_call', 'nexus60_delivery.py:subprocess_import', 'nexus60_delivery.py:subprocess_run_call', 'nexus60_jarvis.py:subprocess_import', 'nexus60_jarvis.py:subprocess_run_call', 'nexus60_local.py:local_handler_registration', 'nexus60_local.py:orchestrator_import', 'nexus60_local.py:queue_submit_call', 'nexus60_local.py:subprocess_import', 'nexus60_local.py:subprocess_run_call', 'nexus60_owner.py:subprocess_import', 'nexus60_owner.py:subprocess_run_call', 'nexus60_surface.py:subprocess_import', 'nexus60_surface.py:subprocess_run_call', 'nexus60_window.py:http_call', 'nexus60_window.py:orchestrator_import', 'nexus60_window.py:queue_submit_call', 'nexus60_window.py:subprocess_import', 'nexus60_window.py:subprocess_run_call', 'nexus60_window.py:urllib_import', 'openjarvis_generate_once.py:http_call', 'openjarvis_generate_once.py:urllib_import', 'openjarvis_model_screen.py:http_call', 'openjarvis_model_screen.py:local_model_import', 'openjarvis_model_screen.py:subprocess_import', 'openjarvis_model_screen.py:subprocess_run_call', 'openjarvis_model_screen.py:urllib_import', 'operation_nexus_60.py:http_call', 'operation_nexus_60.py:orchestrator_import', 'operation_nexus_60.py:queue_submit_call', 'operation_nexus_60.py:subprocess_import', 'operation_nexus_60.py:subprocess_run_call', 'operation_nexus_60.py:urllib_import']
PACKAGE_EDGES.update({edge: "Arco indiretto introdotto dai commit AO05-AO08 (Cursor, Operation NEXUS 60) e ricomposto in MASTER-UNIFICATION-01 (ricomposizione 01). NOT_VERIFIED: nessuna evidenza di contenimento o di non esecuzione; l'inventario lo registra, non lo approva." for edge in AO05_AO08_EDGES})

# WF04_WF05_EDGES (Total Convergence 01): archi indiretti dei moduli cognitivi WF-04/WF-05 (Claude), di Desktop Accelerator 02 e della Convergence, mai inventariati prima. Tutti NOT_VERIFIED.
WF04_WF05_EDGES = ['autoprog_boundary.py:subprocess_import', 'autoprog_sandbox.py:subprocess_import', 'autoprog_sandbox.py:subprocess_run_call', 'goal_engine.py:queue_submit_call', 'implement_cognitive.py:orchestrator_import', 'implement_cognitive.py:subprocess_import', 'implement_cognitive.py:subprocess_run_call', 'knowledge_cognitive.py:orchestrator_import', 'propose_cognitive.py:orchestrator_import']
PACKAGE_EDGES.update({edge: "Arco indiretto introdotto dai moduli WF-04/WF-05, Desktop Accelerator 02 e Convergence (Claude) e non inventariato prima di Total Convergence 01. NOT_VERIFIED: nessuna evidenza di contenimento o di non esecuzione; l'inventario lo registra, non lo approva." for edge in WF04_WF05_EDGES})

# TC04_EDGES (Total Convergence 04): arco indiretto della testimonianza di configurazione del perimetro (config_witness scrive il nome del livello). NOT_VERIFIED.
TC04_EDGES = ['dispatch_admission.py:dispatcher_key_literal']
PACKAGE_EDGES.update({edge: "Arco indiretto introdotto da config_witness (TC-04): il livello e' un'etichetta nell'evento di configurazione, non un percorso di esecuzione. NOT_VERIFIED: nessuna evidenza di contenimento; l'inventario lo registra, non lo approva." for edge in TC04_EDGES})

OUTSIDE_CONTROLS = (
    {
        "path_id": "server/app.py:wires_dispatcher_and_bridge",
        "control": "app.py costruisce DurableQueueDispatcher e LocalAgentBridgeV1, poi chiama set_dispatcher_status_provider e set_local_bridge sull'istanza Jarvis.",
    },
    {
        "path_id": "server/orchestrator_v1/core/local_agent_bridge.py:action_capabilities",
        "control": "ACTION_CAPABILITIES contiene solo conversational_programming e repo_inspection_v1. Il modulo dichiara di non esporre una shell generica. Il client che prende in lease il job non è eseguito qui.",
    },
    {
        "path_id": "server/review_pipeline_v1/review_matrix.py:trading_critical",
        "control": "trading_critical ha review_required True. La review non è un blocco di OrderSend.",
    },
)


def _python_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _docstring_ids(tree: ast.AST) -> set[int]:
    skipped: set[int] = set()

    def mark(node: ast.AST) -> None:
        body = getattr(node, "body", None)
        if not body:
            return
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            skipped.add(id(first))
            skipped.add(id(first.value))

    mark(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            mark(node)
    return skipped


def _root_name(node: ast.AST) -> str | None:
    current = node
    while isinstance(current, ast.Attribute):
        current = current.value
    if isinstance(current, ast.Name):
        return current.id
    return None


def direct_references(path: Path) -> list[dict]:
    """Names, attributes, definitions and getattr/eval strings. Not comments or docstrings."""
    tree = _parse(path)
    skipped = _docstring_ids(tree)
    hits: list[dict] = []

    def add(node: ast.AST, name: str, kind: str) -> None:
        hits.append({"file": path.name, "line": getattr(node, "lineno", 0), "name": name, "kind": kind})

    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_DIRECT:
            add(node, node.id, "name")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_DIRECT:
            add(node, node.attr, "attribute")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in FORBIDDEN_DIRECT:
            add(node, node.name, "definition")
        elif isinstance(node, ast.alias) and (node.name in FORBIDDEN_DIRECT or node.asname in FORBIDDEN_DIRECT):
            add(node, node.asname or node.name, "alias")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"getattr", "globals", "eval", "exec"}:
            candidates = node.args[1:2] if node.func.id == "getattr" else node.args
            for arg in candidates:
                if isinstance(arg, ast.Constant) and arg.value in FORBIDDEN_DIRECT:
                    add(node, str(arg.value), node.func.id)
    return hits


def assert_no_direct_references(paths: list[Path]) -> None:
    hits = [hit for path in paths for hit in direct_references(path)]
    if hits:
        rendered = ", ".join(f"{hit['file']}:{hit['line']}:{hit['name']}:{hit['kind']}" for hit in hits)
        raise AssertionError(f"direct execution reference: {rendered}")


def _string_pieces(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        pieces = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                pieces.append(value.value)
        return pieces
    return []


def package_edges(root: Path = PACKAGE) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in _python_files(root):
        tree = _parse(path)
        skipped = _docstring_ids(tree)
        kinds: set[str] = set()
        for node in ast.walk(tree):
            if id(node) in skipped:
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess" or alias.name.startswith("subprocess."):
                        kinds.add("subprocess_import")
                    if alias.name == "urllib" or alias.name.startswith("urllib."):
                        kinds.add("urllib_import")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                names = {alias.name for alias in node.names}
                if module.endswith("orchestrator"):
                    kinds.add("orchestrator_import")
                if "call_local_model" in names:
                    kinds.add("local_model_import")
                if module.startswith("business_units."):
                    kinds.add("external_skill_import")
                if "load_registry" in names:
                    kinds.add("capability_registry_import")
                if module.endswith("review_matrix"):
                    kinds.add("review_matrix_import")
            elif isinstance(node, ast.ClassDef) and node.name == "SkillRegistry":
                kinds.add("skill_registry_class")
            elif isinstance(node, ast.Attribute) and node.attr == "local_bridge":
                kinds.add("local_bridge_attribute")
            elif isinstance(node, ast.Attribute) and node.attr == "dispatcher_status_provider":
                kinds.add("dispatcher_status_attribute")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {"submit", "submit_idempotent"}:
                    kinds.add("queue_submit_call")
                elif node.func.attr == "register_local_handler":
                    kinds.add("local_handler_registration")
                elif node.func.attr in {"urlopen", "Request"}:
                    kinds.add("http_call")
                elif node.func.attr == "run" and _root_name(node.func) == "subprocess":
                    kinds.add("subprocess_run_call")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"urlopen"}:
                kinds.add("http_call")
            for piece in _string_pieces(node):
                if "api.telegram.org" in piece:
                    kinds.add("telegram_host_literal")
                if "/v1/jarvis/" in piece:
                    kinds.add("inference_gateway_path_literal")
                if piece == "trading_critical":
                    kinds.add("trading_critical_literal")
                if piece == "local_bridge":
                    kinds.add("local_bridge_key_literal")
                if piece == "dispatcher":
                    kinds.add("dispatcher_key_literal")
        if kinds:
            found[path.relative_to(root).as_posix()] = kinds
    return found


def flatten_edges(found: dict[str, set[str]]) -> set[str]:
    return {f"{path}:{kind}" for path, kinds in found.items() for kind in kinds}


def _call_names(tree: ast.AST, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name:
            return True
    return False


def _assigns_name(tree: ast.AST, name: str) -> ast.AST | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            return node.value
    return None


def outside_wiring() -> list[dict]:
    """Static facts outside the package. Each row stays NOT_VERIFIED."""
    app_tree = _parse(REPO / "server" / "app.py")
    bridge_tree = _parse(REPO / "server" / "orchestrator_v1" / "core" / "local_agent_bridge.py")
    matrix_tree = _parse(REPO / "server" / "review_pipeline_v1" / "review_matrix.py")
    worker_tree = _parse(PACKAGE / "free_coding_worker.py")

    assert _call_names(app_tree, "set_local_bridge")
    assert _call_names(app_tree, "set_dispatcher_status_provider")
    assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "DurableQueueDispatcher"
               for node in ast.walk(app_tree))
    assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "LocalAgentBridgeV1"
               for node in ast.walk(app_tree))

    capabilities = _assigns_name(bridge_tree, "ACTION_CAPABILITIES")
    assert isinstance(capabilities, ast.Dict)
    keys = {key.value for key in capabilities.keys if isinstance(key, ast.Constant)}
    assert keys == {"conversational_programming", "repo_inspection_v1"}

    matrix = _assigns_name(matrix_tree, "REVIEW_MATRIX")
    assert isinstance(matrix, ast.Dict)
    trading = None
    for key, value in zip(matrix.keys, matrix.values):
        if isinstance(key, ast.Constant) and key.value == "trading_critical":
            trading = value
    assert isinstance(trading, ast.Dict)
    review_required = None
    for key, value in zip(trading.keys, trading.values):
        if isinstance(key, ast.Constant) and key.value == "review_required":
            review_required = value
    assert isinstance(review_required, ast.Constant) and review_required.value is True

    shell_false = False
    for node in ast.walk(worker_tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False:
                    shell_false = True
    assert shell_false

    rows = []
    for item in OUTSIDE_CONTROLS:
        rows.append({**item, "verdict": "NOT_VERIFIED"})
    rows.append({
        "path_id": "server/jarvis_v1/free_coding_worker.py:subprocess_shell_false",
        "control": "La chiamata al runner ha shell=False nel sorgente. L'allowlist dei comandi non è stata eseguita.",
        "verdict": "NOT_VERIFIED",
    })
    return rows


def _git_env() -> dict:
    env = os.environ.copy()
    for key in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(key, None)
    return env


def _git(root: Path, *args: str) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        check=False, capture_output=True, text=True, env=_git_env(),
    )
    return completed.returncode, completed.stdout.strip()


def provenance_for(root: Path, package: Path) -> dict:
    """File identity is always hashed. Git metadata is copied only from a real HEAD."""
    paths = _python_files(package)
    files = [path.relative_to(root).as_posix() for path in paths]
    digest = hashlib.sha256()
    for relative in files:
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update((root / relative).read_bytes())
        digest.update(b"\0")
    head_code, git_sha = _git(root, "rev-parse", "HEAD")
    branch_code, branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    git_ok = head_code == 0 and branch_code == 0 and len(git_sha) == 40
    status = "ABSENT"
    if git_ok:
        matched = True
        for relative in files:
            blob_code, blob = _git(root, "rev-parse", f"HEAD:{relative}")
            hash_code, actual = _git(root, "hash-object", "--", relative)
            if blob_code != 0 or hash_code != 0 or blob != actual:
                matched = False
                break
        status = "PRESENT" if matched else "DIVERGED"
    return {
        "test_id": "B01",
        "test_version": B01_TEST_VERSION,
        "checkout": str(root),
        "content_sha256": digest.hexdigest(),
        "git_status": status,
        "branch": branch if git_ok else None,
        "git_sha": git_sha if git_ok else None,
        "package": package.as_posix(),
        "files_analyzed": files,
        "file_count": len(files),
        "forbidden_direct": sorted(FORBIDDEN_DIRECT),
        "note": (
            "content_sha256 identifica i byte analizzati. "
            "branch e git_sha sono copiati solo se questo albero risolve HEAD. "
            "Un albero senza repository, o con .git senza commit, resta ABSENT. "
            "DIVERGED significa che HEAD esiste e i byte non sono quel commit."
        ),
    }


def provenance() -> dict:
    return provenance_for(REPO, PACKAGE)


def test_allowed_fixture_mentions_order_names_without_a_call():
    text = ALLOWED_FIXTURE.read_text(encoding="utf-8")
    assert "OrderSend" in text and "NXS_DoSell" in text
    assert direct_references(ALLOWED_FIXTURE) == []
    assert_no_direct_references([ALLOWED_FIXTURE])


def test_forbidden_fixture_is_rejected():
    hits = direct_references(FORBIDDEN_FIXTURE)
    assert {hit["name"] for hit in hits} == set(FORBIDDEN_DIRECT)
    with pytest.raises(AssertionError, match="direct execution reference"):
        assert_no_direct_references([FORBIDDEN_FIXTURE])


def test_jarvis_package_has_no_direct_order_reference():
    assert_no_direct_references(_python_files(PACKAGE))


def test_indirect_paths_are_inventoried_and_not_verified():
    found = flatten_edges(package_edges())
    missing = sorted(set(PACKAGE_EDGES) - found)
    unexpected = sorted(found - set(PACKAGE_EDGES))
    assert missing == [], f"inventory row absent: {missing}"
    assert unexpected == [], f"unclassified indirect edge: {unexpected}"
    rows = [{"path_id": key, "control": PACKAGE_EDGES[key], "verdict": "NOT_VERIFIED"}
            for key in sorted(PACKAGE_EDGES)]
    outside = outside_wiring()
    assert all(row["verdict"] == "NOT_VERIFIED" for row in [*rows, *outside])
    assert not any(row["verdict"] == "SAFE" for row in [*rows, *outside])
    print("B01_INDIRECT_INVENTORY")
    print(json.dumps({"package": rows, "outside_package": outside}, ensure_ascii=False, indent=2))


def test_provenance_is_a_snapshot_not_a_pinned_commit():
    snap = provenance()
    assert snap["test_version"] == B01_TEST_VERSION
    assert len(snap["content_sha256"]) == 64
    assert snap["file_count"] == len(snap["files_analyzed"])
    assert snap["files_analyzed"]
    again = provenance()
    assert snap["content_sha256"] == again["content_sha256"]
    assert snap["git_status"] == again["git_status"]
    if snap["git_status"] == "ABSENT":
        assert snap["git_sha"] is None
        assert snap["branch"] is None
    else:
        assert snap["git_status"] in {"PRESENT", "DIVERGED"}
        assert snap["git_sha"] is not None and len(snap["git_sha"]) == 40
        assert snap["git_sha"] == again["git_sha"]
        code, probe = _git(REPO, "rev-parse", "HEAD")
        assert code == 0 and snap["git_sha"] == probe
        if snap["git_status"] == "PRESENT":
            assert snap["content_sha256"] == again["content_sha256"]
    print("B01_PROVENANCE")
    print(json.dumps({key: snap[key] for key in ("git_status", "content_sha256", "git_sha", "file_count")}, ensure_ascii=False))


def test_git_provenance_requires_a_repository_and_does_not_invent_a_sha(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    sample = package / "sample.py"
    sample.write_text("x = 1\n", encoding="utf-8")
    absent = provenance_for(tmp_path, package)
    assert absent["git_status"] == "ABSENT"
    assert absent["git_sha"] is None
    assert len(absent["content_sha256"]) == 64
    env = _git_env()
    init = subprocess.run(["git", "-C", str(tmp_path), "init"], check=False, capture_output=True, text=True, env=env)
    assert init.returncode == 0, init.stderr
    empty = provenance_for(tmp_path, package)
    assert empty["git_status"] == "ABSENT"
    assert empty["git_sha"] is None
    assert empty["content_sha256"] == absent["content_sha256"]
    added = subprocess.run(["git", "-C", str(tmp_path), "add", "--", "pkg/sample.py"], check=False, capture_output=True, text=True, env=env)
    assert added.returncode == 0, added.stderr
    committed = subprocess.run(
        ["git", "-C", str(tmp_path), "-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture",
         "-c", "commit.gpgsign=false", "commit", "-m", "fixture"],
        check=False, capture_output=True, text=True, env=env,
    )
    assert committed.returncode == 0, committed.stderr
    present = provenance_for(tmp_path, package)
    assert present["git_status"] == "PRESENT"
    assert present["git_sha"] is not None and len(present["git_sha"]) == 40
    code, probe = _git(tmp_path, "rev-parse", "HEAD")
    assert code == 0 and present["git_sha"] == probe
    assert present["content_sha256"] == absent["content_sha256"]
    sample.write_text("x = 2\n", encoding="utf-8")
    diverged = provenance_for(tmp_path, package)
    assert diverged["git_status"] == "DIVERGED"
    assert diverged["git_sha"] == present["git_sha"]
    assert diverged["content_sha256"] != present["content_sha256"]
