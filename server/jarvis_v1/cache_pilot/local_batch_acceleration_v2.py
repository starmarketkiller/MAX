"""Offline candidate: deterministic-first, bounded batch, scoped reuse and accounting.
Caller must provide authenticated admission and an exclusive resource reservation.
"""
from jarvis_v1.cache_pilot.local_batch_acceleration import run_batch
def accelerate(worker,jobs,admit,validate,deterministic,resource_ready,*,persistent_cache=None,flight=None):
    if not isinstance(jobs,list) or not 1<=len(jobs)<=8:raise ValueError("batch limit")
    ids=[j["id"] for j in jobs]
    if any(not isinstance(i,str) or not i for i in ids) or len(set(ids))!=len(ids):raise ValueError("job id")
    out={};pending=[]
    for j in jobs:
        i=j["id"]
        if admit(i) is not True:
            out[i]=dict(id=i,status="BLOCKED",model_called=False);continue
        d=deterministic(j)
        if d is not None:
            ok=validate(i,d) is True
            out[i]=dict(id=i,status="CANDIDATE" if ok else "REVIEW_REQUIRED",model_called=False,route="DETERMINISTIC")
            if admit(i) is not True:
                out[i]=dict(id=i,status="BLOCKED",model_called=False);continue
            if ok:out[i]["result"]=d
        else:pending.append(j)
    if pending and resource_ready() is True:
        for r in run_batch(worker,pending,admit,validate,persistent_cache=persistent_cache,resource_ready=resource_ready,flight=flight):
            out[r["id"]]=dict(r,route="LOCAL")
    for j in pending:
        if j["id"] not in out:out[j["id"]]=dict(id=j["id"],status="DEFERRED",model_called=False)
    rows=[out[i] for i in ids]
    return dict(results=rows,metrics=dict(total=len(ids),model_calls=sum(r["model_called"] for r in rows),
        deterministic_candidates=sum(r.get("route")=="DETERMINISTIC" and r["status"]=="CANDIDATE" for r in rows),
        reused_candidates=sum(r.get("route")=="LOCAL" and r["status"]=="CANDIDATE" and not r["model_called"] for r in rows),
        deferred=sum(r["status"]=="DEFERRED" for r in rows)))
