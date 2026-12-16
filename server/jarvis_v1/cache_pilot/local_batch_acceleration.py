"""Bounded local worker batching, exact request deduplication within one run.
No automatic fallback, tool execution, persistent cache or production dispatch.
"""
import json,hashlib
from contextlib import ExitStack
def run_batch(worker,jobs,admit,validate,*,max_jobs=8,persistent_cache=None,resource_ready=lambda:True,flight=None,guard=None):
    if not isinstance(jobs,list) or not 1<=len(jobs)<=max_jobs or max_jobs>8:
        raise ValueError("batch limit")
    seen=set();cache={};out=[]
    for job in jobs:
        jid=job["id"]
        if not isinstance(jid,str) or not jid or jid in seen:raise ValueError("job id")
        seen.add(jid)
        if admit(jid) is not True:
            out.append(dict(id=jid,status="BLOCKED",model_called=False));continue
        if resource_ready() is not True:
            out.append(dict(id=jid,status="DEFERRED",model_called=False));continue
        prompt=job.get("prompt")
        if not isinstance(prompt,str) or not 1<=len(prompt)<=6000:
            out.append(dict(id=jid,status="BLOCKED",model_called=False));continue
        key=hashlib.sha256(json.dumps([prompt,"ministral-3:3b",2048,256],ensure_ascii=False).encode()).hexdigest()
        with ExitStack() as stack:
            if flight is not None:
                try:
                    stack.enter_context(flight.hold(prompt))
                except TimeoutError:
                    out.append(dict(id=jid,status="DEFERRED",model_called=False));continue
                if admit(jid) is not True:
                    out.append(dict(id=jid,status="BLOCKED",model_called=False));continue
                if resource_ready() is not True:
                    out.append(dict(id=jid,status="DEFERRED",model_called=False));continue
                # Persistent cache is authoritative for cross-process reuse.
                cache.pop(key,None)
            if key not in cache and persistent_cache is not None:
                raw = persistent_cache.get(prompt)
                if raw is not None:
                    cache[key] = raw
            if key in cache:
                raw=cache[key];called=False
            else:
                if resource_ready() is not True or admit(jid) is not True:
                    out.append(dict(id=jid,status="DEFERRED",model_called=False));continue
                result=worker.call_local_model(prompt,model="ministral-3:3b",num_ctx=2048,num_predict=256,temperature=0,timeout=60,json_mode=True,ensure_single_resident=False,keep_alive=0)
                called=True
                if result.get("success") is not True:
                    from orchestrator_v1.core.ollama_worker import is_admission_denial
                    if is_admission_denial(result.get("error")):
                        out.append(dict(id=jid,status="DEFERRED",model_called=False,admission="WAIT"))
                        for rest in jobs[jobs.index(job)+1:]:
                            out.append(dict(id=rest["id"],status="DEFERRED",model_called=False,admission="WAIT"))
                        break
                    out.append(dict(id=jid,status="LOCAL_FAILED",model_called=True));break
                raw=result.get("response_text")
            try:
                if not isinstance(raw,str) or len(raw)>16000:raise ValueError()
                value=json.loads(raw)
                if validate(jid,value) is not True:raise ValueError()
            except Exception:
                out.append(dict(id=jid,status="REVIEW_REQUIRED",model_called=called));continue
            if admit(jid) is not True or resource_ready() is not True:
                out.append(dict(id=jid,status="BLOCKED",model_called=called));continue
            # F-R1: the final admission and the publication are ONE step under the caller's guard (the same lock a revocation takes);
            # publish only after a fresh admit, and take the entry back if the grant is lost right after.
            with (guard() if guard is not None else ExitStack()):
                if admit(jid) is not True or resource_ready() is not True:
                    out.append(dict(id=jid,status="BLOCKED",model_called=called));continue
                cache[key]=raw
                if persistent_cache is not None and called:
                    persistent_cache.put(prompt, raw)
                    if admit(jid) is not True or resource_ready() is not True:
                        if hasattr(persistent_cache,"discard"):persistent_cache.discard(prompt)
                        cache.pop(key,None)
                        out.append(dict(id=jid,status="BLOCKED",model_called=called));continue
            out.append(dict(id=jid,status="CANDIDATE",model_called=called,result=value))
    return out
