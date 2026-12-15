# Gate 02 port of NEXUS-RESEARCH/DEPENDENCY_IMPACT_01/impact.py (source sha256 1d64184bd30c9e56155a355c6d931e71212b112e509f65de7acf2ac6e9dd254d); advisory only, no execution authority.
"""Read-only advisory projection of canonical Work Graph; no state mutation."""
from collections import defaultdict,deque
from orchestrator_v1.core.shared_cognitive_state import CANONICAL_CONFIDENCE

def impact(state,changed):
    try:
        snap=state.snapshot()
        graph=snap["work_graph"]
        ids=[r["id"] for r in graph["workstreams"]]
        known=set(ids)
        if len(known)!=len(ids) or not changed or not set(changed)<=known:raise ValueError("unknown or duplicate node")
        reverse=defaultdict(set); uncertain=[]
        for e in graph["dependencies"]:
            if e["from_id"] not in known or e["to_id"] not in known:raise ValueError("dangling edge")
            if e["relation"]!="DEPENDS_ON" or e["provenance"]["confidence"] not in CANONICAL_CONFIDENCE:
                uncertain.append(e);continue
            reverse[e["to_id"]].add(e["from_id"])
        seen=set(changed);q=deque(sorted(seen))
        while q:
            for n in sorted(reverse[q.popleft()]):
                if n not in seen:seen.add(n);q.append(n)
        if state.snapshot()!=snap:raise ValueError("snapshot changed")
        return {"status":"REVIEW_REQUIRED" if uncertain else "IMPACT_CANDIDATE","affected":sorted(seen-set(changed)),"revision":snap["revision"],"execution_authorized":False}
    except Exception:return {"status":"UNKNOWN","affected":[],"execution_authorized":False}
