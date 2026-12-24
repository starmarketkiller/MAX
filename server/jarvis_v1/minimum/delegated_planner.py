"""DA01 delegated planning: Jarvis (operator identity) chooses the next admissible mission inside an owner delegation.

Sources, in order: the Mission Factory inbox (specs -> validated missions), then the existing catalog. Candidates are
ranked by overlap with the delegation objectives and by Knowledge/Failure Memory (functions with recorded lessons get
the lessons injected anyway; repeatedly quarantined missions are not re-planned without a new authorization).
Inside the perimeter -> queued under the delegation (approved_by = operator identity, verifiable). Outside -> proposal
WAITING_APPROVAL for the owner, never blocking the admissible ones. Trading missions that need an independent
qualification are left to the qualification gate (not planned here).

OAC-01: inbox JSON is authenticated and admitted before any reference or test runs. Malformed files are isolated.
A crash after catalog write and before rename reconciles without rebuilding."""
import fnmatch
import glob
import json
import os
import re

from . import common, delegation as D, knowledge

_WORD = re.compile(r"[a-zA-Z0-9_àèéìòù]{4,}")


def _done_count(did):
    return sum(1 for r in common.read_jsonl(D._dir() / (did + ".activity.jsonl")) if r.get("kind") == "MISSION_DONE")


def _score(rec, m):
    obj = {w.lower() for o in rec["objectives"] for w in _WORD.findall(o)}
    text = " ".join([m.get("title", ""), m.get("goal", ""), " ".join(m.get("tags") or [])])
    return len(obj & {w.lower() for w in _WORD.findall(text)})


def _isolate(path, suffix):
    dest = path + suffix
    if os.path.exists(dest):
        dest = path + suffix + "." + common.sha256_text(path)[:8]
    os.replace(path, dest)
    return dest


def child_perimeter(rec, mission):
    """Every child path must sit inside the delegation. The historical perimeter_check only sees the first microtask."""
    why = D.perimeter_check(rec, mission)
    if why:
        return why
    for mt in mission.get("microtasks") or []:
        for f in mt.get("files_allowed") or []:
            if f.startswith("(addestramento)"):
                continue
            if not any(fnmatch.fnmatchcase(f, g) for g in rec["file_globs"]):
                return "FILE_NOT_DELEGATED:" + f
        if not set(mt.get("allowed_imports") or []) <= {"bisect", "datetime", "json", "math", "re", "collections", "itertools", "functools", "hashlib", "string"}:
            return "IMPORT_NOT_DELEGATED"
    return None


def catalog_matches(spec, mission):
    """Reconcile only when the existing catalog mission still matches the admitted contract, not merely the id."""
    if not mission or spec.get("mission_id") != mission.get("mission_id"):
        return False
    if spec.get("goal") and spec.get("goal") != mission.get("goal"):
        return False
    kids = mission.get("microtasks") or []
    if spec.get("children"):
        if len(spec["children"]) != len(kids):
            return False
        for child, mt in zip(spec["children"], kids):
            if not _child_contract_matches(child, mt):
                return False
        return True
    mt = kids[0] if kids else {}
    return _child_contract_matches(spec, mt)


def _child_contract_matches(spec, mt):
    contract = mt.get("contract") or {}
    if spec.get("function") != mt.get("function") or spec.get("tests") != mt.get("acceptance_tests"):
        return False
    if spec.get("module") and spec.get("module") != mt.get("module"):
        return False
    if spec.get("signature") and spec.get("signature") != (contract.get("signature") or mt.get("inputs_outputs")):
        return False
    if spec.get("rules") and spec.get("rules") != contract.get("rules"):
        return False
    if spec.get("allowed_imports") is not None and sorted(spec.get("allowed_imports") or []) != sorted(mt.get("allowed_imports") or []):
        return False
    if mt.get("contract_sha256") and spec.get("contract_sha256") not in (None, mt.get("contract_sha256")):
        return False
    return True


def _inbox(rec):
    from . import loop, mission_factory as F
    out = []
    inbox = loop.CATALOG_DIR / "factory_inbox"
    for p in sorted(glob.glob(str(inbox / "*.json"))):
        name = os.path.basename(p)
        try:
            with open(p, encoding="utf-8") as fh:
                spec = json.load(fh)
        except (OSError, ValueError) as e:
            D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": name, "reason": "MALFORMED_JSON:" + type(e).__name__})
            _isolate(p, ".rejected")
            continue
        try:
            admitted = F.prevalidate_dag(spec)
        except Exception as e:  # noqa: BLE001 - a bad spec never blocks planning and never executes
            D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": name, "reason": str(e)[:200]})
            _isolate(p, ".rejected")
            continue
        catalog_existing = loop.CATALOG_DIR / "factory" / (admitted["mission_id"] + ".json")
        if catalog_existing.exists():
            existing = common.read_json(catalog_existing, {})
            if not catalog_matches(admitted, existing):
                D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": name, "reason": "CATALOG_SPEC_MISMATCH"})
                _isolate(p, ".rejected")
                continue
            D.activity(rec["delegation_id"], "FACTORY_RECONCILED", {"mission_id": admitted["mission_id"], "spec": name})
            _isolate(p, ".processed")
            out.append(admitted["mission_id"])
            continue
        preview = {"mission_id": admitted["mission_id"], "title": admitted["title"], "goal": admitted["goal"],
                   "tags": admitted.get("tags") or [], "microtasks": [
                       {"files_allowed": ["server/jarvis_v1/minimum/generated/%s.py" % c["module"]],
                        "allowed_imports": c.get("allowed_imports") or [], "budget": dict(F.BUDGET)}
                       for c in admitted["children"]],
                   "integration_authorized": bool(admitted.get("integration_authorized", False))}
        why = child_perimeter(rec, preview)
        if why:
            # Admit the spec, but do not execute reference/tests. The owner still sees an out-of-perimeter proposal.
            proposal = F._mission_from(admitted, [F._microtask(admitted, c, c["microtask_id"]) for c in admitted["children"]],
                                       "0" * 64, "pre-admission-proposal")
            proposal["integration_authorized"] = False
            try:
                F.write(proposal, [])
                F.submit(proposal, source="jarvis-operator:%s (fuori delega: %s)" % (rec["delegation_id"], why))
            except Exception:  # noqa: BLE001
                pass
            D.activity(rec["delegation_id"], "OUT_OF_PERIMETER", {"mission_id": admitted["mission_id"], "reason": why})
            D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": name, "reason": "PRE_ADMISSION:" + why})
            _isolate(p, ".rejected")
            continue
        try:
            m, oracles, rep = F.build_untrusted(spec)
            F.write(m, oracles)
            out.append(m["mission_id"])
            D.activity(rec["delegation_id"], "FACTORY_BUILT", {"mission_id": m["mission_id"], "oracle_cases": rep["oracle_cases"],
                                                              "host_exec": False})
            _isolate(p, ".processed")
        except Exception as e:  # noqa: BLE001
            D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": name, "reason": str(e)[:200]})
            _isolate(p, ".rejected")
    return out


def seed_delegated(rec, m):
    from . import integrity, loop
    q = loop.queue()
    man = loop.manifest_for(m, approval="AUTO", created_by=rec["operator"])
    q.submit(man, action="minimum_loop", action_params={"mission_id": m["mission_id"], "delegation_id": rec["delegation_id"],
                                                        "approved_by": rec["operator"], "approved_digest": integrity.approval_digest(man, m)})
    q.transition(man["task_id"], "QUEUED")
    D.activity(rec["delegation_id"], "MISSION_PLANNED", {"mission_id": m["mission_id"], "task_id": man["task_id"],
                                                        "lessons": len(knowledge.retrieve(m.get("goal", ""), m.get("tags", []), limit=5))})
    return man["task_id"]


def plan(did):
    """Seed at most one admissible mission. Returns a summary; raises DelegationError when the delegation cannot act."""
    from . import loop, mission_factory as F
    rec = D.load(did)
    if _done_count(did) >= rec["resources"]["max_missions"]:
        raise D.DelegationError("MISSION_BUDGET_EXHAUSTED")
    built = _inbox(rec)
    q = loop.queue()
    mine = [r for r in q.list_all() if (r.get("action_params") or {}).get("delegation_id") == did]
    pending = [r["task_id"] for r in mine if r["state"] in ("QUEUED", "RUNNING")]
    if pending:
        return {"pending": pending, "built": built}
    existing = {r["task_id"] for r in q.list_all()}
    cat = loop.load_catalog()
    cands = sorted(cat.values(), key=lambda m: (-_score(rec, m), m["mission_id"]))
    proposals = []
    for m in cands:
        mid = m["mission_id"]
        if not any(fnmatch.fnmatchcase(mid, p) for p in rec["mission_patterns"]) or loop.task_id_for(mid) in existing:
            continue
        if m.get("requires_independent_qualification"):
            D.activity(did, "AWAITING_INDEPENDENT_QUALIFICATION", {"mission_id": mid})
            continue
        why = child_perimeter(rec, m)
        if why:
            proposals.append({"mission_id": mid, "reason": why})
            D.activity(did, "OUT_OF_PERIMETER", {"mission_id": mid, "reason": why})
            try:
                F.submit(m, source="jarvis-operator:%s (fuori delega: %s)" % (did, why))
            except Exception:  # noqa: BLE001
                pass
            continue
        return {"seeded": seed_delegated(rec, m), "mission_id": mid, "score": _score(rec, m), "proposals": proposals, "built": built}
    return {"seeded": None, "proposals": proposals, "built": built}
