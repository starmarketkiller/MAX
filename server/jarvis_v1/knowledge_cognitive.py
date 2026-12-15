"""WF-04 / Mission 1: a read-only knowledge mission through the ORIGINAL path (Jarvis queue -> dispatcher -> Orchestrator._run_local -> local model).

No second runtime, queue, governor or evidence store. What this adds is only what the path lacked:

  * knowledge is retrieved under an admission DERIVED FROM THE MISSION CLAIM (principal_admission.admit_from_claim), inside the run - never a
    declared label, and a denial blocks the task with a stable code instead of reading anything;
  * the answer is judged by an oracle computed MECHANICALLY from the retrieved source text (a `field: value` line), never given to the model,
    and a retrieval miss is told apart from a wrong answer;
  * the evidence (a Research Memory OBSERVATION) is written inside apply(), i.e. under the same claim + admission gate that guards every effect,
    so a STOP or a revoked claim at that moment writes nothing; the canonical memory file is never appended.

An answer verified by this oracle is `LOCAL_INFERENCE` evidence about extraction from retrieved text. It is not a business result, not an
independent review, and not evidence that the retrieved note is true."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from orchestrator_v1.core.ollama_worker import try_parse_json
from orchestrator_v1.core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from jarvis_v1.ministral_task_compiler import encode_bounded_output
from jarvis_v1.vault_context import build_context_pack

ACTION = "knowledge_answer"
TEMPLATE = "knowledge-field-lookup-v1"
MAX_PROMPT_CHARS = 2400
FIELD_RX = r"^\s*(?:[-*]\s*)?[*_`]*{field}[*_`]*\s*:\s*(.+?)\s*$"      # one `field: value` line; the template is fixed BEFORE any run


def norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" `*_.").casefold()      # decoration only: backticks, emphasis, trailing full stop


def derive_oracle(texts, field: str):
    """(value, status). The value the sources themselves state for `field`; None when the text does not state it or states two different ones."""
    pattern = re.compile(FIELD_RX.format(field=re.escape(field)), re.I | re.M)
    found = {norm(m.group(1)) for text in texts for m in pattern.finditer(text)}
    if not found:
        return None, "RETRIEVAL_MISSED"
    if len(found) > 1:
        return None, "RETRIEVAL_AMBIGUOUS"
    return next(iter(found)), "ORACLE_OK"


def manifest(task_id: str, owner_user: str, tenant_id: str = "tenant-1") -> dict:
    from datetime import datetime, timezone
    return {
        "task_id": task_id, "title": "knowledge answer", "objective": "answer from retrieved knowledge",
        "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0",
        "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": ["json_structured_output"], "deterministic_tools_available": False,
        "repo_scope": "read-only", "files_allowed": [], "files_forbidden": [".env", "holdout"],
        "dependencies": [], "blockers": [], "expected_artifacts": [TEMPLATE],
        "success_criteria": ["answer equals the value the retrieved source states"], "verifier": "knowledge-oracle",
        "estimated_complexity": "TRIVIAL", "estimated_runtime": "3m", "premium_allowed": False,
        "preferred_executor": "TIER1_LOCAL_CHEAP", "fallback_executors": [], "approval_required": "AUTO",
        "created_by": "jarvis:" + owner_user, "created_at": datetime.now(timezone.utc).isoformat(),
        "tenant_id": tenant_id, "account_scope_id": None,
    }


class KnowledgeAnswerHandler(LocalTaskHandler):
    json_mode = True

    def __init__(self, memory=None, canonical_memory_path=None):
        self.memory = memory
        if memory is not None and canonical_memory_path is not None and Path(memory.path).resolve() == Path(canonical_memory_path).resolve():
            raise ValueError("the canonical research memory is never appended by a mission")

    # called by Orchestrator._run_local right before build_prompt, with an admission factory bound to THIS claim
    def retrieve_with_admission(self, record, admit):
        params = record.get("action_params") or {}
        principal = admit(("vault",))
        pack = build_context_pack(str(params["query"]), top_k=3, integrity=True, principal=principal)
        return {"namespace": pack["namespace"], "notes": pack["notes"],
                "admission": {"proof_kind": principal.proof_kind, "task_id": principal.task_id, "proof_id": principal.proof_id}}

    def _passages(self, record):
        retrieved = record.get("retrieved") or {}
        return [n["snippet"] for n in retrieved.get("notes", [])]

    def build_prompt(self, task_record) -> str:
        params = task_record.get("action_params") or {}
        context = "\n\n".join("[%s]\n%s" % (n["source"], n["snippet"]) for n in (task_record.get("retrieved") or {}).get("notes", []))
        return ("Use ONLY the notes below.\n\n" + context[:MAX_PROMPT_CHARS] + "\n\nQuestion: what value does the note give for the field `"
                + str(params["field"]) + "`? Reply with JSON {\"value\": \"<exact text>\"} and no other text.")

    def verify(self, task_record, response_text) -> VerifyResult:
        field = str((task_record.get("action_params") or {})["field"])
        expected, status = derive_oracle(self._passages(task_record), field)
        parsed = try_parse_json(response_text) or {}
        given = parsed.get("value") if isinstance(parsed, dict) else None
        passed = expected is not None and norm(given) == expected
        visible = {"field": field, "value": given, "oracle_status": status if expected is None else ("MATCH" if passed else "MISMATCH"),
                   "summary": "Risposta verificata dalla fonte: %s=%s" % (field, given) if passed else "Risposta non verificata (%s)" % status}
        return VerifyResult(passed=passed, parsed_output=visible, errors=[] if passed else ["%s %r" % (status, visible)],
                            is_logic_error=not passed)

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        notes = (task_record.get("retrieved") or {}).get("notes", [])
        evidence = {"source": None, "source_sha256": None, "written": False, "record_id": None}
        if notes:
            top = notes[0]
            evidence.update(source=top["source"], source_sha256=top.get("sha256"), source_version=top.get("source_version"),
                            epistemic=top.get("epistemic"), excerpt_sha256=top.get("excerpt_sha256"))
        if self.memory is not None and verify_result.passed and evidence["source_sha256"]:
            record_id = "OBS-KNOW-" + re.sub(r"[^A-Z0-9]", "", task_record["task_id"].upper())[:80]
            evidence["record_id"] = record_id
            if self.memory.get(record_id) is None:
                self.memory.append(
                    "OBSERVATION", record_id, {
                        "statement": "local model extracted %s from a retrieved note; verified against the note text" % verify_result.parsed_output["field"],
                        "scope": "EXPLORATORY",
                        "dataset": {"dataset_id": "KNOWLEDGE_ANSWER", "split": "outside_splits", "exposure": "DISCOVERY_REUSE"},
                        "values": {"task_id": task_record["task_id"], "oracle_status": verify_result.parsed_output["oracle_status"]},
                        "evidence_level": "EXPLORATORY",
                        "not_evidence_for": ["approval", "execution", "owner_receipt", "truth_of_the_source"]},
                    author="knowledge_cognitive", origin="RULE_ENGINE", project="NEXUS", family="KNOWLEDGE_ANSWER",
                    provenance=[{"kind": "FILE", "ref": evidence["source"], "sha256": evidence["source_sha256"]}])
                evidence["written"] = True
        out = dict(verify_result.parsed_output or {})
        out["evidence"] = evidence
        out["admission"] = (task_record.get("retrieved") or {}).get("admission")
        return ApplyResult(artifacts_created=[encode_bounded_output(ACTION, task_record["task_id"], out)])
