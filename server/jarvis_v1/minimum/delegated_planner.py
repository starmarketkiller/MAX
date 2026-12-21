"""DA01 delegated planning: Jarvis (operator identity) chooses the next admissible mission inside an owner delegation.

Sources, in order: the Mission Factory inbox (specs -> validated missions), then the existing catalog. Candidates are
ranked by overlap with the delegation objectives and by Knowledge/Failure Memory (functions with recorded lessons get
the lessons injected anyway; repeatedly quarantined missions are not re-planned without a new authorization).
Inside the perimeter -> queued under the delegation (approved_by = operator identity, verifiable). Outside -> proposal
WAITING_APPROVAL for the owner, never blocking the admissible ones. Trading missions that need an independent
qualification are left to the qualification gate (not planned here)."""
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


def _inbox(rec):
    from . import loop, mission_factory as F
    out = []
    for p in sorted(glob.glob(str(loop.CATALOG_DIR / "factory_inbox" / "*.json"))):
        spec = json.load(open(p, encoding="utf-8"))
        try:
            m, o, rep = F.build(spec)
            F.write(m, o)
            out.append(m["mission_id"])
            D.activity(rec["delegation_id"], "FACTORY_BUILT", {"mission_id": m["mission_id"], "oracle_cases": rep["oracle_cases"]})
        except Exception as e:  # noqa: BLE001 - a bad spec never blocks planning
            D.activity(rec["delegation_id"], "FACTORY_REJECTED", {"spec": p.split("\\")[-1].split("/")[-1], "reason": str(e)[:200]})
        os.replace(p, p + ".processed")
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
        why = D.perimeter_check(rec, m)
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
