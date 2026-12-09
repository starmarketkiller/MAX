"""Deterministic checker for one server-allowlisted Python module.

The module text is data. This checker parses it and does not import it,
execute it, or fall back to the frozen specialist fixture. A valid JSON
document is not a pass. An interpretation is never promoted.
"""
from __future__ import annotations

import ast
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from jarvis_v1.engineering_inventory import SourceAllowlist, production_sources

VERIFIER_VERSION = "source-verifier-2"
MISSION_ID = "JV-ORCH-19"
CAPABILITY_ID = "engineering_source_verifier"
AUTHORIZED_MODULE = "mission_sequence_runner.py"
SUBJECT = "allowlisted_source"


def authorized_path(allowlist: SourceAllowlist | None = None) -> Path | None:
    """The one approved copy of the Engineering module. Two copies are a refusal."""
    chosen = allowlist or SourceAllowlist(production_sources())
    found = [path for path in chosen.approved if path.name == AUTHORIZED_MODULE]
    if len(found) != 1:
        return None
    return found[0]


def build_source_document(*, claims, source_id: str, input_sha256: str, task_id: str = "JV19_SOURCE") -> dict:
    from jarvis_v1.engineering_specialist import payload_sha256

    payload = {
        "verifier_version": VERIFIER_VERSION,
        "source_id": source_id,
        "claims": claims,
    }
    output_sha = payload_sha256(payload)
    raw = f"{MISSION_ID}|{input_sha256}|{output_sha}"
    return {
        "mission_id": MISSION_ID,
        "task_id": task_id,
        "capability_id": CAPABILITY_ID,
        "provider_id": "deterministic:source_verifier",
        "model": "NONE",
        "model_digest": "NONE",
        "input_sha256": input_sha256,
        "invocation_id": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "output_sha256": output_sha,
        "result_state": "VERIFICATION_PENDING",
        "verifier_state": "VERIFICATION_PENDING",
        "verification_subject": SUBJECT,
        "source_id": source_id,
        "verifier_version": VERIFIER_VERSION,
        "evidence": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "provenance": "deterministic_source_verifier",
        "model_payload": payload,
        "observation": {
            "model": "NONE",
            "verified_outcome": "VERIFICATION_PENDING",
            "cost": 0,
            "retries": 0,
            "reused": False,
        },
        "queue_state_unchanged": True,
        "limits": [
            "The checker does not execute the module.",
            "An interpretation is not evidence.",
            "JSON validity is not a pass.",
        ],
        "commands_executed": [],
    }


def evaluate_source_document(document: dict, *, allowlist: SourceAllowlist | None = None) -> dict:
    """Judge the stored claims. Do not read a path named only by the document."""
    document = dict(document)
    loaded = _load_declared(document, allowlist)
    if loaded["code"] != "READY":
        return _finish(document, loaded["code"], [], passed=False, state="VERIFIED_FAIL")
    outcomes = _claim_outcomes(loaded["text"], (document.get("model_payload") or {}).get("claims"))
    if any(item["outcome"] == "FALSE" for item in outcomes):
        return _finish(document, "VERIFIED_FAIL", outcomes, passed=False, state="VERIFIED_FAIL")
    if not outcomes or any(item["outcome"] == "UNKNOWN" for item in outcomes):
        return _finish(document, "VERIFICATION_UNKNOWN", outcomes, passed=False, state="VERIFICATION_UNKNOWN")
    return _finish(document, "VERIFIED_PASS", outcomes, passed=True, state="VERIFIED_PASS")


def reconcile_allowlisted(root: Path, ledger=None, *, task_id: str | None = None,
                          allow_verify: bool = True, document: dict | None = None,
                          path: Path | None = None, allowlist: SourceAllowlist | None = None) -> dict:
    from jarvis_v1.engineering_specialist import (
        RESULT_CONTRACT_SCHEMA, RESULT_FILE, _ledger_once, load_persisted, persist_json)

    stored_path = path or (Path(root) / RESULT_FILE)
    if document is None:
        if not stored_path.is_file():
            return {"code": "ARTIFACT_MISSING", "promoted": False, "result": None,
                    "verification": None, "ledger_appended": False, "model_called": False}
        document = load_persisted(stored_path, schema=RESULT_CONTRACT_SCHEMA)
    mismatch = _digest_code(document, allowlist)
    if mismatch:
        return {"code": mismatch, "promoted": False, "result": document,
                "verification": document.get("verification"), "ledger_appended": False,
                "model_called": False}
    if document.get("verifier_state") == "VERIFICATION_PENDING" and allow_verify:
        document = evaluate_source_document(document, allowlist=allowlist)
        document = persist_json(stored_path, document, schema=RESULT_CONTRACT_SCHEMA)
    elif document.get("verifier_state") == "VERIFIED_PASS":
        fresh = evaluate_source_document(document, allowlist=allowlist)
        if fresh.get("verifier_state") != "VERIFIED_PASS":
            return {"code": fresh.get("verifier_state") or "VERIFIED_FAIL", "promoted": False,
                    "result": document, "verification": fresh.get("verification"),
                    "ledger_appended": False, "model_called": False}
    appended = _record(ledger, document, task_id, _ledger_once)
    state = document.get("verifier_state")
    promoted = document.get("result_state") == "RESULT_DELIVERED" and state == "VERIFIED_PASS"
    code = "RECOVERED" if state == "VERIFIED_PASS" else state
    return {"code": code, "promoted": promoted, "result": document,
            "verification": document.get("verification"), "ledger_appended": appended,
            "model_called": False}


def deliver_allowlisted(root: Path, ledger=None, *, task_id: str | None = None,
                        document: dict | None = None, path: Path | None = None,
                        allowlist: SourceAllowlist | None = None) -> dict:
    from jarvis_v1.engineering_specialist import RESULT_CONTRACT_SCHEMA, _ledger_once, persist_json

    stored_path = path or (Path(root) / "specialist_result.json")
    mismatch = _digest_code(document, allowlist)
    if mismatch or document is None:
        return {"code": mismatch or "SOURCE_ABSENT", "promoted": False, "model_called": False, "result": document}
    fresh = evaluate_source_document(document, allowlist=allowlist)
    if fresh.get("verifier_state") != "VERIFIED_PASS" or document.get("verifier_state") != "VERIFIED_PASS":
        return {"code": "NOT_VERIFIED", "promoted": False, "model_called": False, "result": document}
    document = dict(document)
    document["result_state"] = "RESULT_DELIVERED"
    document["observation"] = dict(document.get("observation") or {})
    document["observation"]["verified_outcome"] = "VERIFIED_PASS"
    written = persist_json(stored_path, document, schema=RESULT_CONTRACT_SCHEMA)
    _record(ledger, written, task_id, _ledger_once)
    return {"code": "RESULT_DELIVERED", "promoted": True, "result": written, "model_called": False}


def _digest_code(document: dict | None, allowlist) -> str | None:
    if not isinstance(document, dict):
        return "SOURCE_ABSENT"
    if document.get("verification_subject") != SUBJECT:
        return "INPUT_MISMATCH"
    loaded = _load_declared(document, allowlist)
    if loaded["code"] == "DENIED":
        return "DENIED_OUTSIDE"
    if loaded["code"] != "READY":
        return loaded["code"]
    if document.get("input_sha256") != loaded["sha256"]:
        return "INPUT_MISMATCH"
    payload = document.get("model_payload")
    if isinstance(payload, dict) and payload.get("source_id") not in {None, document.get("source_id")}:
        return "INPUT_MISMATCH"
    return None


def _load_declared(document: dict, allowlist) -> dict:
    chosen = allowlist or SourceAllowlist(production_sources())
    path = authorized_path(chosen)
    if path is None:
        return {"code": "SOURCE_ABSENT"}
    declared = document.get("source_id")
    if not _names_same_path(declared, path):
        return {"code": "DENIED"}
    loaded = chosen.text_if_approved(path)
    if loaded.get("status") != "HASHED" or not isinstance(loaded.get("text"), str):
        return {"code": "SOURCE_ABSENT"}
    if loaded.get("sha256") != hashlib.sha256(loaded["text"].encode("utf-8")).hexdigest():
        return {"code": "INPUT_MISMATCH"}
    return {"code": "READY", "text": loaded["text"], "sha256": loaded["sha256"], "path": path}


def _names_same_path(declared, path: Path) -> bool:
    if not isinstance(declared, str) or not declared.strip():
        return False
    normalized = declared.replace("\\", "/")
    known = {str(path).replace("\\", "/"), path.as_posix()}
    return normalized in known


def _claim_outcomes(source: str, claims) -> list[dict]:
    if not isinstance(claims, list) or not claims:
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [{"id": "source", "kind": "parse", "outcome": "UNKNOWN", "evidence": None}]
    symbols = {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".", 1)[0])
    references = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    lines = source.splitlines()
    outcomes = []
    for index, claim in enumerate(claims):
        outcomes.append(_one_claim(claim, index, symbols, imports, references, lines))
    return outcomes


def _one_claim(claim, index: int, symbols: set, imports: set, references: set, lines: list[str]) -> dict:
    if not isinstance(claim, dict):
        return {"id": str(index), "kind": "malformed", "outcome": "FALSE", "evidence": None}
    kind = claim.get("kind")
    claim_id = str(claim.get("id") or index)
    if kind == "interpretation":
        return {"id": claim_id, "kind": kind, "outcome": "UNKNOWN", "evidence": None}
    if kind == "symbol":
        name = claim.get("name")
        found = isinstance(name, str) and name in symbols
        return {"id": claim_id, "kind": kind, "outcome": "DEMONSTRATED" if found else "FALSE",
                "evidence": name if found else None}
    if kind == "import":
        name = claim.get("name")
        found = isinstance(name, str) and name in imports
        return {"id": claim_id, "kind": kind, "outcome": "DEMONSTRATED" if found else "FALSE",
                "evidence": name if found else None}
    if kind == "reference":
        name = claim.get("name")
        found = isinstance(name, str) and name in references
        return {"id": claim_id, "kind": kind, "outcome": "DEMONSTRATED" if found else "FALSE",
                "evidence": name if found else None}
    if kind == "citation":
        line_number = claim.get("line")
        text = claim.get("text")
        if not isinstance(line_number, int) or line_number < 1 or line_number > len(lines):
            return {"id": claim_id, "kind": kind, "outcome": "FALSE", "evidence": None}
        if not isinstance(text, str) or not text or text not in lines[line_number - 1]:
            return {"id": claim_id, "kind": kind, "outcome": "FALSE", "evidence": None}
        return {"id": claim_id, "kind": kind, "outcome": "DEMONSTRATED",
                "evidence": f"{line_number}:{text}"}
    return {"id": claim_id, "kind": str(kind), "outcome": "UNKNOWN", "evidence": None}


def _finish(document: dict, code: str, outcomes: list, *, passed: bool, state: str) -> dict:
    updated = dict(document)
    updated["verifier_state"] = state
    updated["result_state"] = "DELIVERY_PENDING" if state == "VERIFIED_PASS" else state
    updated["evidence"] = {"claim_outcomes": outcomes, "commands_executed": []}
    updated["verification"] = {
        "passed": passed,
        "independent": True,
        "verifier_version": VERIFIER_VERSION,
        "errors": [] if passed else [code if code != "VERIFIED_PASS" else "UNDEMONSTRATED"],
        "commands_executed": [],
        "checked_source": SUBJECT,
        "claim_outcomes": outcomes,
        "overall": state,
        "limits": updated.get("limits"),
    }
    observation = dict(updated.get("observation") or {})
    observation["verified_outcome"] = state
    updated["observation"] = observation
    if code == "INPUT_MISMATCH":
        updated["verification"]["errors"] = ["INPUT_MISMATCH"]
        updated["verifier_state"] = "VERIFIED_FAIL"
        updated["result_state"] = "VERIFIED_FAIL"
        observation["verified_outcome"] = "VERIFIED_FAIL"
    return updated


def _record(ledger, document: dict, task_id: str | None, ledger_once) -> bool:
    from jarvis_v1.engineering_specialist import LEDGER_EVENT_FOR_STATE

    if ledger is None:
        return False
    state = document.get("verifier_state")
    event = LEDGER_EVENT_FOR_STATE.get(state, "TOOL_USED")
    return ledger_once(
        ledger, event, task_id or document.get("task_id") or "UNKNOWN",
        document.get("invocation_id") or "UNKNOWN",
        {
            "mission_id": MISSION_ID,
            "invocation_id": document.get("invocation_id"),
            "result_state": document.get("result_state"),
            "verifier_state": state,
            "input_sha256": document.get("input_sha256"),
            "output_sha256": document.get("output_sha256"),
            "verifier_version": VERIFIER_VERSION,
            "premium": 0,
            "commands_executed": [],
        })
