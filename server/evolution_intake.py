"""Read-only evolution intake over the existing CompanyControlPlane.
Drafts are not Research Memory records, approvals, or runnable missions.
"""
from research_scripts.research_intelligence_v1 import gates, review

def project_gaps(model, memory=None):
    """Project blocked work items into bounded reconnaissance drafts."""
    if not isinstance(model, dict):
        raise ValueError("control plane model required")
    seen = set()
    drafts = []
    for item in model.get("work_items", []):
        if item.get("normalized_status") != "BLOCKED":
            continue
        key = item.get("id")
        dept = item.get("department_id")
        if not isinstance(key, str) or not key or not isinstance(dept, str) or not dept:
            continue
        pid = review.proposal_id(dept + ":" + key, "GAP_RECONNAISSANCE")
        if pid in seen or (memory is not None and memory.current(pid) is not None):
            continue
        seen.add(pid)
        body = {
            "proposal_class": "PROCESS_IMPROVEMENT",
            "title": "Investigate blocked capability",
            "rationale": "A canonical work item reports BLOCKED; cause and remedy are not verified.",
            "steps": ["Recover accumulated research", "Inspect acquired repositories",
                      "Inspect NEXUS code", "Recover experimental evidence",
                      "Compare alternatives and define acceptance tests"],
            "status": "PROPOSED", "reversible": True,
            "revert_plan": "Discard draft; no change has been applied.",
            "touches_frozen_or_live": True, "requires": ["HUMAN_APPROVAL"],
        }
        gates.check_proposal(body)
        drafts.append({"id": pid, "department_id": dept, "work_item_id": key,
                       "source_status": item.get("raw_status"),
                       "source_provenance": item.get("provenance"),
                       "body": body, "state": "DRAFT_ONLY", "executable": False,
                       "research_first": "PENDING", "verification": "NOT_VERIFIED"})
    return {"drafts": sorted(drafts, key=lambda x: x["id"]),
            "scope": "BLOCKED_COMPANY_WORK_ITEMS", "executable": False,
            "memory_checked": memory is not None}


def project_verified_gaps():
    """Read the repository's original research memory; never create it.
    
    This is an offline candidate projection, not a live runtime endpoint.
    """
    from pathlib import Path
    from company_control_plane import CompanyControlPlane
    from research_scripts.research_intelligence_v1.memory import ResearchMemory, DEFAULT_PATH, sha256_file

    path = Path(DEFAULT_PATH)
    checkpoint = path.with_name(path.stem + ".checkpoints.jsonl")
    def unavailable(reason):
        return {"drafts": [], "executable": False, "memory_checked": False,
                "memory_state": reason}
    try:
        if not path.is_file() or not checkpoint.is_file():
            return unavailable("MISSING")
        before = (sha256_file(path), sha256_file(checkpoint))
        memory = ResearchMemory(str(path))
        if memory.verify():
            return unavailable("INVALID")
        result = project_gaps(CompanyControlPlane().build(), memory)
        bind_sequence_research(result)
        result["implementation_inventory"] = project_implementation_inventory()
        if before != (sha256_file(path), sha256_file(checkpoint)):
            return unavailable("CHANGED")
        result.update(memory_state="VERIFIED_SNAPSHOT", memory_records=len(memory.records),
                      memory_head=memory.head_hash(), memory_sha256=before[0],
                      checkpoint_sha256=before[1])
        return result
    except (OSError, ValueError, KeyError, TypeError):
        return unavailable("UNREADABLE")


def bind_sequence_research(result):
    """Reuse the canonical sequence catalog; evidence pointers, not approval."""
    from sequence_research_read_model import SequenceResearchCatalog, FILES
    from research_scripts.research_intelligence_v1.memory import sha256_file

    catalog = SequenceResearchCatalog()
    try:
        before = {name: sha256_file(catalog.artifact_dir / name) for name in FILES.values()}
        data = catalog.build(force=True)
        after = {name: sha256_file(catalog.artifact_dir / name) for name in FILES.values()}
        valid = before == after and not data["warnings"]
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    for draft in result["drafts"]:
        evidence = {"state": "UNAVAILABLE", "claim_ids": [], "source_ids": [],
                    "outcome_tested": None, "validation": "NOT_VERIFIED"}
        key = draft["work_item_id"]
        row = data["sequences"].get(key[3:]) if valid and key.startswith("WI-SEQ-") else None
        if row and row.get("implementation_status") == draft["source_status"]:
            evidence.update(state="REFERENCES_BOUND",
                            sequence_id=row["sequence_id"],
                            mechanism_id=row["mechanism_id"],
                            claim_ids=sorted(set(row.get("source_claim_ids") or [])),
                            source_ids=sorted({x["source_id"] for x in row.get("sources", [])}),
                            outcome_tested=row.get("provenance", {}).get("outcome_tested"),
                            catalog_hashes=before)
        draft["research_evidence"] = evidence
        draft["asset_coverage"] = {
            "research": evidence["state"],
            "acquired_repositories": "NOT_CHECKED",
            "nexus_code": "NOT_CHECKED",
            "experimental_evidence": "NOT_CHECKED",
        }
    return result


def project_implementation_inventory():
    """Expose the existing census as historical evidence, not current runtime truth."""
    from strategy_census_read_model import StrategyCensusCatalog, SOURCES
    from research_scripts.research_intelligence_v1.memory import sha256_file

    def unavailable():
        return {"state": "UNAVAILABLE", "items": [], "current_code_verified": False}
    try:
        before = {name: sha256_file(path) for name, path in SOURCES.items()}
        data = StrategyCensusCatalog().build()
        if data["warnings"] or before != {name: sha256_file(path) for name, path in SOURCES.items()}:
            return unavailable()
        rows = data["items"]
        ids = [row["strategy_id"] for row in rows]
        if len(set(ids)) != len(ids) or data["count"] != len(rows):
            return unavailable()
        return {"state": "HISTORICAL_CENSUS", "items": rows,
                "count": len(rows), "artifact_hashes": before,
                "discrepancies": data["source_discrepancies"],
                "possible_audit_exclusions": data["possibly_excluded"],
                "current_code_verified": False, "operational": None,
                "sequence_mapping": "NOT_ESTABLISHED"}
    except (OSError, ValueError, KeyError, TypeError):
        return unavailable()
