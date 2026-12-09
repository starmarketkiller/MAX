"""Read-only mission plan for Master V100 requirements NEW-01..NEW-14.

The planner hashes the Master and the JV-ORCH-04 report, then writes a
manifest. It does not submit queue tasks, does not authorize work, and does
not infer dependencies from numeric order. A gap in the source stays UNKNOWN.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .engineering_inventory import (
    KNOWN_MASTER_SHA256, MASTER_FILENAME, _forbidden_name, _symlink)

PLAN_MISSION_ID = "engineering-v100-mission-plan"
PLAN_VERSION = "jv-orch-05a-v1"
PLAN_DEPARTMENT = "system_development"
PLAN_STATE = "PLANNED_NOT_AUTHORIZED"
CANONICAL_REPORT_SHA256 = "158866654521b576f10838343c7663d819da58ef7261abfacc3cb5b2af123d23"
REQUIRED_IDS = tuple(f"NEW-{index:02d}" for index in range(1, 15))
MANIFEST_NAME = "mission_plan.json"
MARKDOWN_NAME = "mission_plan.md"
_ID_TOKEN = re.compile(r"^NEW-(\d{2})$")
_BACKTICK = re.compile(r"`([^`]+)`")
_PREREQ = re.compile(
    r"senza\s+((?:NEW-\d{2})(?:/(?:\d{2}|NEW-\d{2}))+)\s+non è serio\s+([^;]+)")
_NONE = re.compile(
    r"senza\s+((?:NEW-\d{2})(?:/(?:\d{2}|NEW-\d{2}))+)\s+nessuna\s+([^;]+)")
_EFFECT = re.compile(
    r"((?:NEW-\d{2})(?:/(?:\d{2}|NEW-\d{2}))+)\s+rendono\s+([^.;]+)")


def production_plan_sources() -> "PlanSources":
    root = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
    return PlanSources(
        master=root / MASTER_FILENAME,
        report=root / "JV_ORCH_04_ENGINEERING_INVENTORY.json",
        expected_master_sha256=KNOWN_MASTER_SHA256,
        expected_report_sha256=CANONICAL_REPORT_SHA256,
    )


class PlanSources:
    """Server-selected inputs. Message metadata cannot replace them."""

    def __init__(self, master, report, expected_master_sha256, expected_report_sha256):
        self.master = Path(master)
        self.report = Path(report)
        self.expected_master_sha256 = expected_master_sha256
        self.expected_report_sha256 = expected_report_sha256
        self.byte_reads: list[Path] = []


def _expand_ids(token: str) -> list[str]:
    pieces = token.split("/")
    expanded = []
    head = pieces[0]
    if not _ID_TOKEN.match(head):
        return []
    expanded.append(head)
    for piece in pieces[1:]:
        if _ID_TOKEN.match(piece):
            expanded.append(piece)
        elif piece.isdigit():
            expanded.append(f"NEW-{int(piece):02d}")
        else:
            return []
    return expanded


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _plain(value: str) -> str:
    return value.replace("**", "").strip()


def _line_containing(text: str, needle: str) -> str:
    for line in text.splitlines():
        if needle in line:
            return line.strip()
    return "UNKNOWN"


def parse_requirements(master_text: str) -> list[dict] | None:
    """Return the 14 table rows, or None when the source does not contain exactly those ids."""
    found = []
    seen = set()
    for number, line in enumerate(master_text.splitlines(), start=1):
        if not line.startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 5 or not _ID_TOKEN.match(cells[0]):
            continue
        requirement_id = cells[0]
        if requirement_id in seen:
            return None
        seen.add(requirement_id)
        title = _plain(cells[2]) if cells[2] else "UNKNOWN"
        objective = cells[3] if cells[3] else "UNKNOWN"
        acceptance = cells[4] if cells[4] else "UNKNOWN"
        found.append({
            "requirement_id": requirement_id,
            "priority": cells[1] or "UNKNOWN",
            "title": title or "UNKNOWN",
            "objective": objective,
            "acceptance_criteria": acceptance,
            "source_line": number,
            "source_excerpt": line.strip(),
            "cited_components": _BACKTICK.findall(line),
        })
    if tuple(item["requirement_id"] for item in found) != REQUIRED_IDS:
        return None
    return found


def parse_dependency_groups(master_text: str) -> list[dict]:
    """Groups stated by the dependency sentence. No numeric-order edges."""
    line = _line_containing(master_text, "Matrice delle dipendenze")
    if line == "UNKNOWN":
        return []
    found = []
    patterns = (
        (_PREREQ, "required_for_outcome"),
        (_NONE, "required_for_outcome"),
        (_EFFECT, "stated_effect"),
    )
    for pattern, relation in patterns:
        for match in pattern.finditer(line):
            members = _expand_ids(match.group(1))
            if not members:
                continue
            found.append((match.start(), {
                "relation": relation,
                "members": members,
                "outcome": match.group(2).strip(),
                "depends_on_edges": [],
                "source_excerpt": line,
            }))
    found.sort(key=lambda item: item[0])
    return [item for _start, item in found]


def _inventory_index(inventory: dict) -> dict[str, dict]:
    classification = inventory.get("classification") if isinstance(inventory, dict) else None
    rows = classification.get("requirements") if isinstance(classification, dict) else None
    if not isinstance(rows, list):
        return {}
    return {
        row.get("requirement_id"): row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("requirement_id"), str)
    }


def _evidence_group(row: dict | None) -> tuple[int, str]:
    claim = (row or {}).get("implementation_claim")
    verification = (row or {}).get("verification")
    if claim == "DEMONSTRATED" and verification == "VERIFIED":
        return 1, "DEMONSTRATED_BY_AVAILABLE_EVIDENCE"
    if claim == "POTENTIALLY_PRESENT" and verification == "NOT_VERIFIED":
        return 2, "POTENTIALLY_PRESENT_UNVERIFIED"
    if claim == "ABSENT_WITH_EVIDENCE" and verification == "VERIFIED":
        return 3, "NEW_IMPLEMENTATION_SUPPORTED"
    return 4, "INSUFFICIENT_INFORMATION"


def build_plan(master_text: str, inventory: dict, master_sha: str, report_sha: str) -> dict | None:
    requirements = parse_requirements(master_text)
    if requirements is None:
        return None
    groups = parse_dependency_groups(master_text)
    index = _inventory_index(inventory)
    observations = inventory.get("observations") if isinstance(inventory, dict) else None
    if observations is None:
        unmapped = "UNKNOWN"
    else:
        unmapped = [
            {
                "observation_id": item.get("observation_id"),
                "source_id": item.get("source_id"),
                "kind": item.get("kind"),
                "mapped_to_requirement": False,
                "implementation_claim": "NOT_CLAIMED",
                "verification": "NOT_VERIFIED",
            }
            for item in observations
            if isinstance(item, dict) and item.get("kind") == "observed_symbol"
        ]
    proposals = []
    for requirement in requirements:
        requirement_id = requirement["requirement_id"]
        row = index.get(requirement_id)
        group, label = _evidence_group(row)
        memberships = [
            {
                "relation": item["relation"],
                "outcome": item["outcome"],
                "members": list(item["members"]),
            }
            for item in groups
            if requirement_id in item["members"]
        ]
        if row is None:
            available = "UNKNOWN"
            missing = ["inventory row for this requirement is absent from the canonical report"]
        else:
            available = [{
                "kind": "documentary_inventory_row",
                "documentary_rows": row.get("documentary_rows"),
                "mentioned_in_sources": list(row.get("mentioned_in_sources") or []),
                "implementation_claim": row.get("implementation_claim") or "UNKNOWN",
                "verification": row.get("verification") or "UNKNOWN",
                "supports_implementation": False,
            }]
            missing = [
                "verification is NOT_VERIFIED" if row.get("verification") == "NOT_VERIFIED" else "verification status is not a passing test",
                "behavior outside the JV-ORCH-04 allowlist was not searched",
                "acceptance criteria have not been executed",
            ]
        proposals.append({
            "requirement_id": requirement_id,
            "department": PLAN_DEPARTMENT,
            "priority": requirement["priority"],
            "title": requirement["title"],
            "objective": requirement["objective"],
            "requested_result": requirement["title"],
            "source_line": requirement["source_line"],
            "source_excerpt": requirement["source_excerpt"],
            "acceptance_criteria": requirement["acceptance_criteria"],
            "cited_components": list(requirement["cited_components"]),
            "constraints": {
                "priority": requirement["priority"],
                "real_trading_authorized": False,
                "epistemic_context": _line_containing(master_text, "Origine e onestà epistemica"),
                "trading_constraint": _line_containing(master_text, "Nessuna nuova capacità autorizza trading reale"),
                "send_gate": _line_containing(master_text, "gate di invio"),
            },
            "depends_on_canonical_report": {
                "mission_id": inventory.get("mission_id") if isinstance(inventory, dict) else "UNKNOWN",
                "sha256": report_sha,
                "relation": "plan_input",
            },
            "depends_on_requirements": [],
            "dependency_groups": memberships,
            "dependency_status": "STATED_GROUP" if memberships else "UNKNOWN",
            "available_evidence": available,
            "missing_evidence": missing,
            "reconnaissance_required": True,
            "reconnaissance_reason": _line_containing(
                master_text, "controllare risorse esistenti e test prima di definire implementazione"),
            "tests": [{
                "kind": "to_design_from_source",
                "text": requirement["acceptance_criteria"],
                "status": "NOT_RUN",
            }],
            "authorization_level": "OWNER_APPROVAL_REQUIRED",
            "state": PLAN_STATE,
            "executable": False,
            "evidence_group": group,
            "evidence_group_label": label,
            "code_writing_task": group == 3,
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
    return {
        "manifest_version": PLAN_VERSION,
        "mission_id": PLAN_MISSION_ID,
        "department": PLAN_DEPARTMENT,
        "state": PLAN_STATE,
        "executable": False,
        "code_writing_tasks": 0,
        "sources": {
            "master": {"sha256": master_sha, "expected_sha256": master_sha, "match": True},
            "inventory_report": {
                "sha256": report_sha,
                "expected_sha256": report_sha,
                "match": True,
                "mission_id": inventory.get("mission_id") if isinstance(inventory, dict) else "UNKNOWN",
            },
        },
        "dependency_groups": groups,
        "unmapped_symbol_observations": unmapped,
        "filesystem_isolation": {
            "complete_filesystem_isolation": "NOT_DEMONSTRATED",
            "windows_symlink_creation": "NOT_DEMONSTRATED",
            "windows_error": "WinError 1314",
            "control_present": "A symlink path is refused before read_bytes. This does not demonstrate complete filesystem isolation.",
        },
        "proposals": proposals,
    }


def render_markdown(plan: dict) -> str:
    lines = [
        "# Piano missioni Engineering Master V100",
        "",
        f"- manifest_version: {plan['manifest_version']}",
        f"- mission_id: {plan['mission_id']}",
        f"- department: {plan['department']}",
        f"- state: {plan['state']}",
        "- executable: false",
        f"- master_sha256: {plan['sources']['master']['sha256']}",
        f"- inventory_sha256: {plan['sources']['inventory_report']['sha256']}",
        "",
        "Isolamento completo del filesystem: NOT_DEMONSTRATED. Creazione symlink Windows: NOT_DEMONSTRATED (WinError 1314).",
        "",
        "## Matrice",
        "",
        "| requisito | gruppo | evidenze | lacune | verifica | dipendenze | stato |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for proposal in plan["proposals"]:
        available = proposal["available_evidence"]
        if available == "UNKNOWN":
            evidence = "UNKNOWN"
        else:
            evidence = "riga documentale nell'inventario; supports_implementation=false"
        gaps = "; ".join(proposal["missing_evidence"])
        dependencies = proposal["dependency_status"]
        if proposal["dependency_groups"]:
            dependencies = ", ".join(item["outcome"] for item in proposal["dependency_groups"])
        lines.append(
            f"| {proposal['requirement_id']} | {proposal['evidence_group_label']} | {evidence} | "
            f"{gaps} | NOT_RUN | {dependencies} | {proposal['state']} |")
    lines.extend(["", "## Dipendenze documentate", ""])
    if not plan["dependency_groups"]:
        lines.append("UNKNOWN")
    for group in plan["dependency_groups"]:
        members = ", ".join(group["members"])
        lines.append(f"- {group['relation']}: {members} → {group['outcome']}. Nessun arco fra i membri.")
    lines.extend(["", "Nessuna proposta è autorizzata all'esecuzione.", ""])
    return "\n".join(lines)


def _load_exact(path: Path, expected: str, reads: list[Path]) -> tuple[bytes | None, str]:
    if _forbidden_name(path) or _symlink(path):
        return None, "PATH_DENIED"
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return None, "DOCUMENT_ABSENT"
    if _forbidden_name(resolved) or _symlink(resolved):
        return None, "PATH_DENIED"
    if resolved != path.resolve():
        return None, "PATH_DENIED"
    try:
        data = resolved.read_bytes()
    except OSError:
        return None, "DOCUMENT_ABSENT"
    reads.append(resolved)
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected:
        return None, "DIGEST_MISMATCH"
    return data, "OK"


def consult_plan(root: Path, sources: PlanSources, ledger=None, requirement_id: str | None = None) -> dict:
    """Verify digests, then return the stored plan. A second call does not rewrite it."""
    if requirement_id is not None and requirement_id not in REQUIRED_IDS:
        return {"status": "REJECTED", "code": "UNKNOWN_REQUIREMENT", "executed": False,
                "executable": False, "repository_analysis": False}
    root = Path(root)
    manifest_path = root / MANIFEST_NAME
    master_bytes, master_code = _load_exact(
        sources.master, sources.expected_master_sha256, sources.byte_reads)
    if master_bytes is None:
        return _stop(master_code)
    report_bytes, report_code = _load_exact(
        sources.report, sources.expected_report_sha256, sources.byte_reads)
    if report_bytes is None:
        return _stop(report_code)
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _stop("PLAN_UNREADABLE")
        stored_master = ((existing.get("sources") or {}).get("master") or {}).get("sha256")
        stored_report = ((existing.get("sources") or {}).get("inventory_report") or {}).get("sha256")
        if stored_master != sources.expected_master_sha256 or stored_report != sources.expected_report_sha256:
            return _stop("DIGEST_MISMATCH")
        if ledger is not None:
            ledger.append("TASK_STATUS_REQUESTED", None, {
                "view": "MISSION_PLAN",
                "mission_id": PLAN_MISSION_ID,
                "executed": False,
                "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            }, actor="mission_plan_readonly")
        return _ready(existing, executed=False, manifest_path=manifest_path, requirement_id=requirement_id)
    try:
        master_text = master_bytes.decode("utf-8")
        inventory = json.loads(report_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _stop("DOCUMENT_UNREADABLE")
    plan = build_plan(
        master_text, inventory, sources.expected_master_sha256, sources.expected_report_sha256)
    if plan is None:
        return _stop("REQUIREMENT_SET_MISMATCH")
    root.mkdir(parents=True, exist_ok=True)
    body = json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    markdown = render_markdown(plan)
    json_hash = _write(root, MANIFEST_NAME, body)
    _write(root, MARKDOWN_NAME, markdown)
    if ledger is not None:
        ledger.append("FILE_READ", None, {
            "mission_id": PLAN_MISSION_ID,
            "path": str(sources.master),
            "sha256": sources.expected_master_sha256,
            "status": "HASHED",
            "verification": "NOT_VERIFIED",
        }, actor="mission_plan_readonly")
        ledger.append("FILE_READ", None, {
            "mission_id": PLAN_MISSION_ID,
            "path": str(sources.report),
            "sha256": sources.expected_report_sha256,
            "status": "HASHED",
            "verification": "NOT_VERIFIED",
        }, actor="mission_plan_readonly")
        ledger.append("TOOL_USED", None, {
            "tool": "mission_plan_readonly",
            "mission_id": PLAN_MISSION_ID,
            "proposals": len(plan["proposals"]),
            "executable": False,
            "state": PLAN_STATE,
            "manifest_sha256": json_hash,
            "provenance": "deterministic_readonly",
        }, actor="mission_plan_readonly")
    return _ready(plan, executed=True, manifest_path=manifest_path, requirement_id=requirement_id)


def _write(root: Path, name: str, body: str) -> str:
    raw = body.encode("utf-8")
    target = root / name
    temporary = root / f".{name}.tmp"
    temporary.write_bytes(raw)
    os.replace(temporary, target)
    return hashlib.sha256(raw).hexdigest()


def _stop(code: str) -> dict:
    return {"status": "STOP", "code": code, "executed": False, "executable": False,
            "repository_analysis": False, "plan": None}


def _ready(plan: dict, *, executed: bool, manifest_path: Path, requirement_id: str | None) -> dict:
    proposal = None
    if requirement_id is not None:
        proposal = next(
            (item for item in plan.get("proposals") or [] if item.get("requirement_id") == requirement_id),
            None)
        if proposal is None:
            return {"status": "REJECTED", "code": "UNKNOWN_REQUIREMENT", "executed": False,
                    "executable": False, "repository_analysis": False}
    return {
        "status": "READY",
        "code": "PLANNED_NOT_AUTHORIZED",
        "executed": executed,
        "executable": False,
        "repository_analysis": False,
        "plan": plan,
        "proposal": proposal,
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    }
