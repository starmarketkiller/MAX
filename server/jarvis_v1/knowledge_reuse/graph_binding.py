"""Isolated advisory reuse gate. Explicit trusted mapping, no execution authority."""
from orchestrator_v1.core.dependency_impact_checked import checked_impact
from jarvis_v1.knowledge_reuse.bound_knowledge import read_bound
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest
from jarvis_v1 import service_delegation as sd

def graph_pin(graph):
    return digest(graph.snapshot()["work_graph"])

def read_graph_bound(svc,cache,store,secret,state,source_id,prompt,*,graph,work_id,pin,required,load_claims):
    try:
        # Whole graph pin deliberately conservative: unrelated edits also require review.
        kind="graph-fixture:"+digest([source_id,prompt,work_id,pin,required])
        def check():
            p=sd.admit_from_delegation(store,secret,queue=svc.queue,kinds=[kind])
            if not p.task_id or p.service_id!="cache-destination" or state.stopped():raise PermissionError("scope")
            p.check()
            snap=graph.snapshot()
            if digest(snap["work_graph"])!=pin:raise ValueError("graph changed")
            result=checked_impact(graph,[work_id])
            if result["status"]!="IMPACT_CANDIDATE" or graph.snapshot()!=snap:raise ValueError("graph unknown")
            return p.delegation_id,snap["revision"]
        before=check()
        raw=read_bound(svc,cache,store,secret,state,source_id,prompt,required=required,load_claims=load_claims)
        if raw is None or check()!=before:return None
        return raw
    except Exception:return None
