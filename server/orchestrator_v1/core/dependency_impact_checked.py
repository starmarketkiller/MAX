# Gate 02 port of NEXUS-RESEARCH/DEPENDENCY_IMPACT_02/consistent_impact.py (source sha256 57f9bed29c617b15cfea1eba769325b755deef52941bc48c7de10a9a245f58d4); advisory only, no execution authority.
"""Advisory only: check canonical edge consistency before projecting impact."""
from orchestrator_v1.core.dependency_impact import impact
def checked_impact(state,changed):
    unknown={"status":"UNKNOWN","affected":[],"execution_authorized":False}
    try:
        snap=state.snapshot()
        g=snap["work_graph"]
        expected={(r["id"],dep) for r in g["workstreams"] for dep in r["dependencies"]}
        edges=[(e["from_id"],e["to_id"]) for e in g["dependencies"] if e["relation"]=="DEPENDS_ON"]
        if len(edges)!=len(set(edges)) or expected!=set(edges):return unknown
        result=impact(state,changed)
        if state.snapshot()!=snap or result.get("revision")!=snap["revision"]:return unknown
        return result
    except Exception:return unknown
