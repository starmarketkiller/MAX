"""MINISTRAL_TASK_COMPILER_V1.

PERSIST_MINISTRAL_BOUNDED_OUTPUT_V1 (2026-10-05): the gate passed (2/3 real
smoke runs COMPLETED with verifier PASS) proved Ministral can do bounded
work on this hardware - but a verified summary/findings/risks that
disappears after verify() has near-zero practical value. No new storage is
introduced: the validated parsed_output is encoded as ONE string inside
RESULT_PACKET_V1.artifacts_created (already a plain array of strings per
contracts/result-packet.schema.json - the exact field _run_local already
populates from ApplyResult.artifacts_created, see
local_bounded_task_handler.py's apply()). encode_bounded_output/
decode_bounded_output below are the only new "mechanism", and it is pure
encode/decode over data that was always going to be in the Result Packet.

Claude (in sessions like this one) authors and refines bounded task
templates OFFLINE; NEXUS then delegates to Ministral through them
deterministically - zero live Claude API call anywhere in this path, now
or later, unless a separate explicit decision adds one. Every template
compiles into the EXACT same TASK_MANIFEST_V1 shape every other task-
creation path already produces - no new manifest schema, no second
routing policy. The local-vs-escalation decision is NOT made here: it is
core/router.py's existing route() function, driven entirely by the
required_capabilities/task_type/risk_level a template sets below. This
module only decides HOW to ask Ministral, never WHETHER to.

Prompt style is informed directly by JARVIS_MINISTRAL_ROUTER_V1's local
benchmark (2026-10-05, ministral-3:3b, i5-7200U, no GPU): a small model
only reliably respects an output schema when every enum/field is spelled
out explicitly and instructions stay short and imperative - see
build_prompt() below.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class SnapshotMismatch(ValueError):
    """The stored bytes, their hash, and the inventory are not one snapshot."""


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class MinistralTaskTemplate:
    template_id: str
    title: str
    task_type: str   # MUST be in the executing agent's allowed_task_types
                     # (agent_capability_registry_v1.json) - route()/find_capable_agents()
                     # already enforce this, nothing here bypasses it.
    work_type: str   # MUST be an existing review_matrix.py work_type - reused, not new.
    instructions: str
    output_contract: dict
    required_capabilities: tuple[str, ...]
    read_only: bool  # True => apply() never sets touches_real_repo_files - Orchestrator
                     # ._run_local then completes directly, no approval gate (nothing to approve).
    max_files: int = 6
    max_file_bytes: int = 20_000


TEMPLATES: dict[str, MinistralTaskTemplate] = {}


def register_template(template: MinistralTaskTemplate) -> None:
    TEMPLATES[template.template_id] = template


# repo_inspection_v1: deliberately the safest possible first template -
# read-only by construction (its own output_contract has no field capable
# of carrying a file write), no shell, no TaskQueue/SharedState mutation.
# work_type="routine_summary" already has review_required=False and
# producer_default="LOCAL_GENERALIST" in review_matrix.py - matches
# LOCAL_FAST_MINISTRAL3B's specialist_role exactly, confirmed before writing
# this, not assumed.
#
# REAL-SMOKE FIX (2026-10-05): the first version of this prompt embedded a
# JSON output_contract with a verbose, hand-written description as the
# VALUE of every field ("string - sintesi in italiano di cosa fanno questi
# file..."). Against the live local Ministral (ministral-3:3b, CPU-only,
# ~4 tok/s) every one of 3 real smoke runs exceeded the 180s budget
# core/orchestrator.py::_run_local already uses - never touched here, per
# explicit instruction not to change shared runtime for this fix. The
# contract below is deliberately minimal: a flat list of short strings
# instead of nested {path, note} objects (one less structural concept for a
# 3B model to track), explicit numeric caps instead of prose, and the
# prompt (build_prompt below) states the shape ONCE as a literal JSON
# skeleton instead of a described contract - no reasoning, no explanation,
# one objective per call.
REPO_INSPECTION_V1 = MinistralTaskTemplate(
    template_id="repo_inspection_v1",
    title="Repo inspection (read-only)",
    task_type="DOCUMENTATION",
    work_type="routine_summary",
    instructions=(
        "Leggi SOLO i file sotto. Non scrivere codice, non eseguire comandi, non spiegare "
        "il ragionamento.\n"
        "Rispondi SOLO con questo JSON, nessun altro testo prima o dopo:\n"
        '{"summary": "massimo 3 frasi", "findings": ["massimo 5 frasi brevi"], '
        '"risks": ["massimo 3 frasi brevi, puo essere vuoto []"]}'
    ),
    output_contract={"summary": "string", "findings": "array[string]", "risks": "array[string]"},
    required_capabilities=("summaries", "json_structured_output"),
    read_only=True,
    max_files=3,
    max_file_bytes=6_000,
)
register_template(REPO_INSPECTION_V1)

# T01 vertical slice. The model may classify and cite; the record count,
# the absent fields, and the input hash come from inventory_failure_report.
ANCHORED_FAILURE_REPORT_V1 = MinistralTaskTemplate(
    template_id="anchored_failure_report_v1",
    title="Anchored failure report",
    task_type="DOCUMENTATION",
    work_type="routine_summary",
    instructions=(
        "Rispondi SOLO con questo JSON, niente testo prima o dopo:\n"
        '{"classification":"expected_classification","cited_ids":["ogni id dei fatti"],'
        '"missing":["ogni campo missing dei fatti"]}\n'
        "Non aggiungere altre chiavi. Una summary o altra prosa non e' accettata.\n"
        "classification, cited_ids e missing copiano i fatti deterministici."
    ),
    output_contract={
        "classification": "string",
        "cited_ids": "array[string]",
        "missing": "array[string]",
    },
    required_capabilities=("summaries", "json_structured_output"),
    read_only=True,
    max_files=1,
    max_file_bytes=4_000,
)
register_template(ANCHORED_FAILURE_REPORT_V1)


def inventory_failure_report(raw):
    """Deterministic facts for one failure document. The model never supplies these."""
    digest = hashlib.sha256(raw).hexdigest()
    empty = {"input_sha256": digest, "ids": [], "count": 0, "missing": ["records"],
             "expected_classification": "insufficient"}
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return empty
    records = document.get("records") if isinstance(document, dict) else None
    if not isinstance(records, list) or not records:
        return empty
    ids = []
    present = set(document.keys())
    for item in records:
        if not isinstance(item, dict):
            continue
        present.update(item.keys())
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id:
            ids.append(item_id)
    missing = []
    required = document.get("required")
    if isinstance(required, list):
        missing = [name for name in required if isinstance(name, str) and name not in present]
    kind = "other"
    first = records[0] if isinstance(records[0], dict) else {}
    if first.get("kind") in {"timeout", "missing_field", "other"}:
        kind = first["kind"]
    return {"input_sha256": digest, "ids": ids, "count": len(ids), "missing": missing,
            "expected_classification": kind}


def attach_input_provenance(action_params, *, source_name, raw, current_head):
    """Store the input hash inside the existing context packet and the facts beside it."""
    if not isinstance(current_head, str) or not (7 <= len(current_head) <= 40) or any(
            char not in "0123456789abcdef" for char in current_head):
        raise ValueError("current_head must be 7 to 40 lowercase hex characters")
    server = Path(__file__).resolve().parents[1]
    orch = str(server / "orchestrator_v1")
    if orch not in sys.path:
        sys.path.insert(0, orch)
    from core.context_packet import build_context_packet

    inventory = inventory_failure_report(raw)
    packet = build_context_packet(
        objective="Classificare solo i record presenti e dichiarare i campi assenti.",
        relevant_findings=[
            f"input_sha256={inventory['input_sha256']}",
            f"record_count={inventory['count']}",
            "missing=" + (",".join(inventory["missing"]) or "none"),
        ],
        canonical_artifacts=[{
            "source_artifact": source_name,
            "canonical_sha256": inventory["input_sha256"],
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": "CANONICAL_ARTIFACT",
        }],
        allowed_files=[source_name],
        exact_question="Quali record sono nel documento e quali campi richiesti mancano?",
        previous_attempts=[], failures=[], tests=[],
        constraints=["Non inventare id.", "Il conteggio resta quello dello strumento."],
        forbidden_actions=["Non leggere file fuori da allowed_files.",
                           "Non chiamare un provider premium."],
        output_required="JSON con classification, cited_ids e missing. Nessuna prosa libera.",
        current_head=current_head)
    if len(raw) > ANCHORED_FAILURE_REPORT_V1.max_file_bytes:
        raise ValueError("authorized snapshot exceeds the template byte limit")
    updated = dict(action_params)
    updated["deterministic_inventory"] = inventory
    updated["authorized_snapshot_b64"] = base64.b64encode(raw).decode("ascii")
    updated["authorized_source_name"] = source_name
    updated["context_packet"] = packet
    return updated


def authorized_snapshot(task_record):
    """Return the bytes frozen at delegation, or raise if they no longer match."""
    params = task_record.get("action_params") or {}
    inventory = params.get("deterministic_inventory")
    encoded = params.get("authorized_snapshot_b64")
    packet = params.get("context_packet") or {}
    artifacts = packet.get("canonical_artifacts") or []
    if not isinstance(inventory, dict) or not isinstance(encoded, str) or not artifacts:
        raise SnapshotMismatch("authorized snapshot missing")
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except ValueError as exc:
        raise SnapshotMismatch("authorized snapshot is not valid base64") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if digest != inventory.get("input_sha256"):
        raise SnapshotMismatch("authorized snapshot hash does not match the inventory")
    if artifacts[0].get("canonical_sha256") != digest:
        raise SnapshotMismatch("context packet hash does not match the authorized snapshot")
    if inventory_failure_report(raw) != inventory:
        raise SnapshotMismatch("inventory does not match the authorized snapshot")
    return raw


def compile_task(template_id, *, goal, relevant_paths, created_by, conversation_id=None,
                 constraints=None, prior_failures=None, verifier_feedback=None):
    """Builds a TASK_MANIFEST_V1 dict + (action, action_params) ready for
    Orchestrator.submit() - the exact same shape every other task-creation
    path in this codebase already produces. Returns data only; never
    touches TaskQueue/Ledger/filesystem itself."""
    template = TEMPLATES[template_id]
    task_id = f"TASK_{uuid.uuid4().hex[:12].upper()}"
    manifest = {
        "task_id": task_id, "title": template.title, "objective": goal,
        "task_type": template.task_type, "work_type": template.work_type,
        "priority": "NORMAL", "risk_level": "A1", "scientific_risk": "NONE",
        "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": list(template.required_capabilities),
        "deterministic_tools_available": False, "repo_scope": "task-scoped",
        "files_allowed": list(relevant_paths), "files_forbidden": [".env", "MQL5/**"],
        "dependencies": [], "blockers": [],
        "expected_artifacts": ["RESULT_PACKET_V1"],
        "success_criteria": [f"output conforme a {template_id} output_contract"],
        "verifier": f"ministral_task_compiler:{template_id}",
        "estimated_complexity": "SMALL", "estimated_runtime": "2m",
        "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": [], "approval_required": "REVIEW_REQUIRED",
        "created_by": created_by, "created_at": _now_iso(),
        "tenant_id": "tenant-1", "account_scope_id": None,
    }
    action_params = {"template_id": template_id}
    if conversation_id:
        action_params["conversation_id"] = conversation_id
    if constraints:
        action_params["constraints"] = constraints
    if prior_failures:
        action_params["prior_failures"] = prior_failures
    if verifier_feedback:
        action_params["rework_instructions"] = verifier_feedback
    return manifest, template_id, action_params


def build_prompt(template_id, task_record, *, project_root):
    """The actual text sent to Ministral. REAL-SMOKE FIX (2026-10-05): no
    longer embeds a verbosely-described JSON output_contract - the required
    shape is stated ONCE, as a literal compact JSON skeleton, inside
    template.instructions. Files are plain delimited text, not JSON-escaped,
    to avoid spending tokens on escape noise. _run_local() calls
    ollama_worker.call_local_model() WITHOUT json_mode=True (see
    core/orchestrator.py, not touched here) - the model is relied on to
    follow 'Rispondi SOLO con questo JSON', same as every existing local
    task."""
    template = TEMPLATES[template_id]
    manifest = task_record["manifest"]
    blocks = []
    if template_id == "anchored_failure_report_v1":
        raw = authorized_snapshot(task_record)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SnapshotMismatch("authorized snapshot is not utf-8") from exc
        source = (task_record.get("action_params") or {}).get("authorized_source_name") or "input"
        blocks.append(f"--- {source} ---\n{text}")
    else:
        root = Path(project_root).resolve()
        for rel in manifest.get("files_allowed", [])[:template.max_files]:
            try:
                full = (root / rel).resolve()
                if full.is_file() and root in full.parents and not full.is_symlink():
                    content = full.read_text(encoding="utf-8")[:template.max_file_bytes]
                    blocks.append(f"--- {rel} ---\n{content}")
            except (OSError, UnicodeDecodeError):
                continue
    facts = (task_record.get("action_params") or {}).get("deterministic_inventory")
    if template_id == "anchored_failure_report_v1" and isinstance(facts, dict):
        blocks.append("FATTI DETERMINISTICI (non modificarli):\n"
                      + json.dumps(facts, ensure_ascii=False))
        blocks.append("Copia questi valori e non aggiungere chiavi:\n"
                      + "classification=" + json.dumps(facts.get("expected_classification"))
                      + "\ncited_ids=" + json.dumps(facts.get("ids"), ensure_ascii=False)
                      + "\nmissing=" + json.dumps(facts.get("missing"), ensure_ascii=False))
    rework = (task_record.get("action_params") or {}).get("rework_instructions")
    prefix = f"{rework}\n\n" if rework else ""
    lines = _constraint_lines(task_record)
    rendered = "\n".join(f"- {item}" for item in lines) if lines else "- nessuno"
    return (prefix + template.instructions +
           f"\n\nOBIETTIVO: {manifest['objective']}\n\n"
           f"VINCOLI:\n{rendered}\n\n" +
           "\n\n".join(blocks))


def _constraint_lines(task_record):
    """Constraints that must survive from the manifest into the prompt."""
    manifest = task_record.get("manifest") or {}
    params = task_record.get("action_params") or {}
    lines = [str(item) for item in (params.get("constraints") or []) if str(item).strip()]
    for item in manifest.get("files_forbidden") or []:
        lines.append(f"file vietato: {item}")
    if manifest.get("premium_allowed") is False:
        lines.append("premium non autorizzato")
    return lines


BOUNDED_OUTPUT_PREFIX = "ministral_bounded_output_v1:"


def encode_bounded_output(template_id, task_id, parsed_output):
    """The only new persistence mechanism this feature adds: one string,
    placed in RESULT_PACKET_V1.artifacts_created (see apply() in
    local_bounded_task_handler.py) - never a second storage, never a schema
    change. template_id/task_id are included so a consumer never needs the
    TaskQueue record just to know what it's looking at."""
    payload = {"template_id": template_id, "task_id": task_id, **parsed_output}
    return BOUNDED_OUTPUT_PREFIX + json.dumps(payload, ensure_ascii=False)


def decode_bounded_output(artifacts_created):
    """Scans a RESULT_PACKET_V1.artifacts_created list for an
    encode_bounded_output() entry and returns the decoded dict, or None if
    none is present (every other task type's artifacts_created - file
    paths, workspace dirs - never starts with BOUNDED_OUTPUT_PREFIX)."""
    for item in artifacts_created or []:
        if isinstance(item, str) and item.startswith(BOUNDED_OUTPUT_PREFIX):
            try:
                return json.loads(item[len(BOUNDED_OUTPUT_PREFIX):])
            except json.JSONDecodeError:
                return None
    return None
