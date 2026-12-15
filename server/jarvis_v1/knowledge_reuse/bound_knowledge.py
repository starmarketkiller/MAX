"""Synthetic read-only composition. Trusted dependency provider, no execution authority."""
from jarvis_v1.knowledge_reuse.knowledge_gate import assess
from jarvis_v1.knowledge_reuse.reviewed_reuse import read_reviewed
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest
from jarvis_v1 import service_delegation as sd

def assess_all(claims,required):
    if not isinstance(required,dict) or not required:return "REVALIDATE"
    # Check all required claims for explicit invalidation before any missing/changed result.
    for c in claims:
        if c.get("claim_id") in required and (c.get("evidence_status") in ("invalidated","conflicting") or c.get("evidence_strength")=="invalid"):
            return "BLOCKED"
    return assess(claims,required)

def read_bound(svc,cache,store,secret,state,source_id,prompt,*,required,load_claims):
    try:
        # Bind dependencies to the same destination delegation used by reviewed_reuse.
        kind="knowledge-fixture:"+digest([source_id,prompt,required])
        def check():
            p=sd.admit_from_delegation(store,secret,queue=svc.queue,kinds=[kind])
            if not p.task_id or p.service_id!="cache-destination" or state.stopped():raise PermissionError("scope")
            p.check()
            return p.delegation_id,assess_all(load_claims(),required)
        before=check()
        if before[1]!="CANDIDATE_ONLY":return None
        raw=read_reviewed(svc,cache,store,secret,state,source_id,prompt)
        if raw is None or check()!=before:return None
        return raw
    except Exception:return None
