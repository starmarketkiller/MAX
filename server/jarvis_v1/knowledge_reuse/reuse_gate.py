"""Synthetic-only read gate over existing V15 cache; never authorizes effects."""
from jarvis_v1 import service_delegation as sd
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest

def read_candidate(cache,queue,store,source_secret,destination_secret,state,*,prompt,expected_raw):
    try:
        # Exact content and prompt grant, not general cache access.
        kind="cache-fixture:"+digest([prompt,expected_raw])
        def admit():
            s=sd.admit_from_delegation(store,source_secret,queue=queue,kinds=[kind])
            d=sd.admit_from_delegation(store,destination_secret,queue=queue,kinds=[kind])
            if not s.task_id or not d.task_id or s.task_id==d.task_id or s.tenant_id!=d.tenant_id or s.issued_by!=d.issued_by or s.service_id!="cache-source" or d.service_id!="cache-destination" or state.stopped():
                raise PermissionError("scope")
            s.check();d.check()
            return s.delegation_id,d.delegation_id
        before=admit()
        raw=cache.get(prompt)
        if raw!=expected_raw or admit()!=before:return None
        return raw
    except Exception:return None
