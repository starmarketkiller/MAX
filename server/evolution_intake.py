"""Read-only evolution intake over the existing CompanyControlPlane.
Drafts are not Research Memory records, approvals, or runnable missions.
"""
from research_scripts.research_intelligence_v1 import gates, review

class CatalogSnapshot:
    """ONE verified acquisition of the 12-artifact sequence catalog, shared by the binders of a single cycle (Evolution 08).
    Same guarantees as the three private acquisitions it replaces: artifact hashes before and after the build must match and the catalog
    must carry no warnings; plus a final `revalidate()` so a change anywhere in the cycle invalidates the whole snapshot.
    Per-cycle only: nothing is persisted and nothing is cached across cycles (an artifact changed between cycles is simply re-read)."""

    def __init__(self, catalog=None):
        from sequence_research_read_model import SequenceResearchCatalog
        self.catalog = catalog if catalog is not None else SequenceResearchCatalog()
        self.hashes, self.data, self.valid = {}, None, False
        self.acquisitions = self.consultations = self.reads = 0
        self._acquire()

    def _hash_all(self):
        from sequence_research_read_model import FILES
        from research_scripts.research_intelligence_v1.memory import sha256_file
        names = list(FILES.values())
        self.reads += len(names)
        return {name: sha256_file(self.catalog.artifact_dir / name) for name in names}

    def _acquire(self):
        self.acquisitions += 1
        try:
            before = self._hash_all()
            data = self.catalog.build(force=True)
            after = self._hash_all()
            self.hashes, self.data = before, data
            self.valid = before == after and not data["warnings"]
        except (OSError, ValueError, KeyError, TypeError):
            self.valid = False

    def revalidate(self):
        """True only if the snapshot was valid and no artifact changed since it was taken."""
        if not self.valid:
            return False
        try:
            return self._hash_all() == self.hashes
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def report(self):
        return {"state": "SHARED_SNAPSHOT" if self.valid else "UNAVAILABLE", "acquisitions": self.acquisitions,
                "consultations": self.consultations, "artifact_reads": self.reads, "artifacts": len(self.hashes),
                "scope": "SINGLE_CYCLE_NOT_PERSISTED"}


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
        snapshot = CatalogSnapshot()
        result = project_gaps(CompanyControlPlane().build(), memory)
        bind_sequence_research(result, snapshot)
        bind_detector_references(result)
        bind_experimental_history(result, memory, snapshot)
        bind_repository_references(result, snapshot)
        result["implementation_inventory"] = project_implementation_inventory()
        if before != (sha256_file(path), sha256_file(checkpoint)):
            return unavailable("CHANGED")
        if not snapshot.revalidate():
            return unavailable("CATALOG_CHANGED")
        result["evidence_pool"] = snapshot.report()
        result["mission_drafts"] = project_mission_drafts(result)
        result.update(memory_state="VERIFIED_SNAPSHOT", memory_records=len(memory.records),
                      memory_head=memory.head_hash(), memory_sha256=before[0],
                      checkpoint_sha256=before[1])
        return result
    except (OSError, ValueError, KeyError, TypeError):
        return unavailable("UNREADABLE")


def bind_sequence_research(result, snapshot=None):
    """Reuse the canonical sequence catalog; evidence pointers, not approval. `snapshot` = the cycle's shared acquisition (None: acquire one)."""
    snap = snapshot if snapshot is not None else CatalogSnapshot()
    snap.consultations += 1
    before, data, valid = snap.hashes, snap.data, snap.valid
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


def bind_detector_references(result):
    """Resolve explicit historical detector references to static source locations.
    No source execution, semantic parity claim, or readiness promotion.
    """
    import ast
    import hashlib
    import json
    from pathlib import Path
    from research_scripts.research_intelligence_v1.memory import sha256_file

    root = Path(__file__).resolve().parent
    registry = root / "research_scripts/phase7/phase7_3/phase7_3_eligible_sequence_families_v1.json"
    code = root / "research_scripts/phase5/build_events.py"
    # Exact reference vocabulary from the historical eligibility builder.
    refs = {
        "BREAKOUT (build_events.py, esistente)": ("BREAKOUT",),
        "FAILED_BREAKOUT (build_events.py, esistente)": ("FAILED_BREAKOUT",),
        "SWEEP (build_events.py, esistente)": ("SWEEP",),
        "SWEEP+RECLAIM (build_events.py, esistente)": ("SWEEP", "RECLAIM"),
        "SWEEP (build_events.py, esistente, assenza di RECLAIM)": ("SWEEP",),
    }
    valid = False
    try:
        raw = registry.read_bytes()
        source = code.read_bytes()
        registry_hash = hashlib.sha256(raw).hexdigest()
        code_hash = hashlib.sha256(source).hexdigest()
        doc = json.loads(raw)
        rows = doc["payload"]["all_sequences"]
        index = {r["sequence_id"]: r for r in rows}
        tree = ast.parse(source, filename="build_events.py")
        lines = {}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "emit" and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)):
                lines.setdefault(node.args[1].value, []).append(node.lineno)
        valid = (len(index) == len(rows)
                 and registry_hash == sha256_file(registry)
                 and code_hash == sha256_file(code))
    except (OSError, ValueError, KeyError, TypeError, SyntaxError):
        pass
    for draft in result["drafts"]:
        evidence = {"state": "UNAVAILABLE", "semantic_parity": "NOT_TESTED",
                    "executable": False}
        research = draft.get("research_evidence", {})
        row = index.get(research.get("sequence_id")) if valid else None
        if row and row.get("mechanism_id") == research.get("mechanism_id") and row.get("readiness_status") == draft["source_status"]:
            reference = row.get("existing_detector_reference")
            names = refs.get(reference)
            evidence.update(state="NO_EXPLICIT_REFERENCE" if reference is None else "UNRESOLVED_REFERENCE",
                            historical_reference=reference,
                            historical_blocking_gaps=row.get("blocking_gaps", []),
                            registry_sha256=registry_hash)
            if names and all(name in lines for name in names):
                evidence.update(state="STATIC_REFERENCE_BOUND",
                                source_path=code.relative_to(root.parent).as_posix(),
                                source_sha256=code_hash,
                                event_lines={name: sorted(lines[name]) for name in names})
        draft["code_evidence"] = evidence
        draft["asset_coverage"]["nexus_code"] = evidence["state"]
    return result


def bind_experimental_history(result, memory, snapshot=None):
    """Preserve exact-ID evidence and historical failure relationships.
    A family name match is not a sequence equivalence claim.
    """
    snap = snapshot if snapshot is not None else CatalogSnapshot()
    snap.consultations += 1
    before, data, valid = snap.hashes, snap.data, snap.valid
    experiments = memory.of_type("EXPERIMENT")
    result["experiment_inventory"] = {
        "state": "HISTORICAL_RECORDS", "count": len(experiments),
        "records": [{"record_id": r["record_id"], "family": r["family"],
                     "result": r["body"].get("result"), "record_hash": r["record_hash"]}
                    for r in experiments],
        "current_runtime_verified": False}
    for draft in result["drafts"]:
        research = draft.get("research_evidence", {})
        sid = research.get("sequence_id")
        evidence = {"state": "UNAVAILABLE", "exact_experiment_refs": [],
                    "failure_relation": None, "repeat_blocked": None,
                    "outcome_validated": False}
        row = data["sequences"].get(sid) if valid else None
        if row and before == research.get("catalog_hashes") and row.get("mechanism_id") == research.get("mechanism_id"):
            relation = row.get("failure_memory_relation")
            matches = [r["record_id"] for r in experiments if r["family"] == sid]
            evidence.update(state="HISTORICAL_FAILURE_CONTEXT",
                            failure_relation=relation,
                            failure_note=row.get("failure_memory_relation_note"),
                            failure_patterns=(row.get("failure_memory") or {}).get("matched_registry_patterns", []),
                            exact_experiment_refs=matches,
                            repeat_blocked=relation == "DIRECT_REPEAT_OF_FAILED_IDEA")
        draft["experimental_evidence"] = evidence
        draft["asset_coverage"]["experimental_evidence"] = evidence["state"]
    return result


def bind_repository_references(result, snapshot=None):
    """Distinguish catalog citations from acquired, inspected repositories."""
    from urllib.parse import urlsplit
    snap = snapshot if snapshot is not None else CatalogSnapshot()
    snap.consultations += 1
    before, data, valid = snap.hashes, snap.data, snap.valid
    for draft in result["drafts"]:
        research = draft.get("research_evidence", {})
        row = data["sequences"].get(research.get("sequence_id")) if valid else None
        evidence = {"state": "UNAVAILABLE", "references": [], "acquisition_verified": False}
        if row and before == research.get("catalog_hashes") and row.get("mechanism_id") == research.get("mechanism_id"):
            refs = []
            for source in row.get("sources", []):
                if source.get("source_type") != "GITHUB_OPENSOURCE":
                    continue
                url = source.get("source_url", "")
                parsed = urlsplit(url)
                parts = parsed.path.strip("/").split("/")
                if parsed.scheme != "https" or parsed.netloc != "github.com" or len(parts) != 2 or not all(parts):
                    continue
                refs.append({"source_id": source["source_id"], "repository": "/".join(parts),
                             "acquisition": "NOT_VERIFIED", "license": "NOT_VERIFIED",
                             "reuse_authorized": False})
            evidence.update(state="CITATIONS_ONLY" if refs else "NO_CATALOG_REFERENCE",
                            references=refs)
        draft["repository_evidence"] = evidence
        draft["asset_coverage"]["acquired_repositories"] = evidence["state"]
    return result


# ---------------------------------------------------------------- Evolution 08 - Mission Factory
RECONNAISSANCE_COMPETENCIES = ("research_recovery", "repository_inspection", "code_inspection",
                               "experimental_evidence_review", "alternatives_comparison")
DISPOSITIONS = ("REUSE", "ADAPT", "REJECT", "RETEST", "UNDETERMINED")


def _disposition(draft):
    """Proposed, never decided. REUSE is not assignable here: no current implementation is verified (static references are not proof).
    UNDETERMINED is used when no REUSE/ADAPT/REJECT/RETEST basis exists in the evidence: nothing is invented to fill the four-way set."""
    exp = draft.get("experimental_evidence", {})
    code = draft.get("code_evidence", {})
    if exp.get("repeat_blocked") is True:
        return "REJECT", "Direct repeat of a previously failed idea (failure memory); needs a materially new hypothesis before any mission."
    if exp.get("failure_relation") == "RELATED_TO_PREVIOUS_FAILURE":
        return "RETEST", "Related to a previous failure: prior evidence exists and must be re-examined; family-name matches are not equivalence."
    if code.get("state") == "STATIC_REFERENCE_BOUND":
        return "ADAPT", "Explicit historical detector reference resolved statically in the original source; functional correctness NOT tested."
    return "UNDETERMINED", "No explicit detector reference and no failure relation in the recovered evidence: the reuse/adapt target is not established."


def project_mission_drafts(result):
    """Structured, NON-executable mission drafts over the gap drafts (read-only, derived only from recovered evidence).
    Reuses the Mission Planner's vocabulary (PLANNED_NOT_AUTHORIZED) but not its Master-V100 parser. Never writes the queue,
    never approves, never changes an authorization level, never marks Research First complete."""
    from jarvis_v1.mission_planner import PLAN_STATE
    import hashlib
    missions = []
    for draft in result.get("drafts", []):
        research, code = draft.get("research_evidence", {}), draft.get("code_evidence", {})
        exp, repo = draft.get("experimental_evidence", {}), draft.get("repository_evidence", {})
        coverage = dict(draft.get("asset_coverage", {}))
        missing = []
        if research.get("state") != "REFERENCES_BOUND":
            missing.append("research: " + str(research.get("state")))
        if code.get("state") != "STATIC_REFERENCE_BOUND":
            missing.append("nexus_code: " + str(code.get("state")))
        if exp.get("state") != "HISTORICAL_FAILURE_CONTEXT":
            missing.append("experimental_evidence: " + str(exp.get("state")))
        if repo.get("state") == "CITATIONS_ONLY":
            missing.append("acquired_repositories: CITATIONS_ONLY (acquisition NOT_VERIFIED, reuse not authorized)")
        elif repo.get("state") != "NO_CATALOG_REFERENCE":
            missing.append("acquired_repositories: " + str(repo.get("state")))
        if not exp.get("exact_experiment_refs"):
            missing.append("experimental_evidence: no exact experiment record in Research Memory")
        missing.append("outcome: not validated (outcome_validated=False)")
        disposition, reason = _disposition(draft)
        missions.append({
            "mission_id": "MD-" + hashlib.sha256(draft["id"].encode()).hexdigest()[:12],
            "draft_id": draft["id"], "work_item_id": draft["work_item_id"], "state": PLAN_STATE, "executable": False,
            "objective": "Reconnaissance of blocked work item %s (%s): recover evidence and define acceptance tests; no implementation." % (
                draft["work_item_id"], draft.get("source_status")),
            "department_id": draft["department_id"],
            "required_competencies": list(RECONNAISSANCE_COMPETENCIES),
            "evidence_recovered": {"sequence_id": research.get("sequence_id"), "mechanism_id": research.get("mechanism_id"),
                                   "claims": len(research.get("claim_ids") or []), "sources": len(research.get("source_ids") or []),
                                   "catalog_hashes_bound": bool(research.get("catalog_hashes")),
                                   "failure_relation": exp.get("failure_relation"), "repeat_blocked": exp.get("repeat_blocked")},
            "implementation_refs": ({"kind": "STATIC_REFERENCE", "path": code.get("source_path"), "sha256": code.get("source_sha256"),
                                     "event_lines": code.get("event_lines"), "semantic_parity": code.get("semantic_parity")}
                                    if code.get("state") == "STATIC_REFERENCE_BOUND" else None),
            "dependencies": {"historical_blocking_gaps": code.get("historical_blocking_gaps", []),
                             "repository_citations": [r["repository"] for r in repo.get("references", [])]},
            "research_first": {"state": draft.get("research_first"), "coverage": coverage, "missing_evidence": missing},
            "constraints": ["not executable", "no write to the production queue", "no self-approval", "no authorization change",
                            "frozen/live components untouched"],
            "acceptance_criteria": ["every missing_evidence item is resolved or explicitly waived by the owner",
                                    "a recovery note exists for each of the five reconnaissance competencies",
                                    "no static reference is presented as functional correctness"],
            "independent_review": {"required": True, "conditions": ["reviewer is not the author", "missing_evidence reviewed item by item"]},
            "authorization_level": "NONE_DRAFT", "requires": list(draft["body"]["requires"]),
            "proposed_disposition": disposition, "disposition_reason": reason, "verification": "NOT_VERIFIED"})
    missions.sort(key=lambda m: m["mission_id"])
    return {"count": len(missions), "executable": False, "missions": missions,
            "summary": {"dispositions": {d: sum(1 for m in missions if m["proposed_disposition"] == d) for d in DISPOSITIONS},
                        "static_detector_references": sum(1 for m in missions if m["implementation_refs"]),
                        "without_explicit_reference": sum(1 for m in missions if not m["implementation_refs"]),
                        "repeat_blocked": sorted(m["work_item_id"] for m in missions if m["evidence_recovered"]["repeat_blocked"]),
                        "related_to_failure": sorted(m["work_item_id"] for m in missions
                                                     if m["evidence_recovered"]["failure_relation"] == "RELATED_TO_PREVIOUS_FAILURE"),
                        "exact_experiment_matches": sum(1 for d in result.get("drafts", [])
                                                        if d.get("experimental_evidence", {}).get("exact_experiment_refs")),
                        "repositories_cited_not_acquired": len({r for m in missions for r in m["dependencies"]["repository_citations"]}),
                        "research_first_pending": sum(1 for m in missions if m["research_first"]["state"] == "PENDING")}}
