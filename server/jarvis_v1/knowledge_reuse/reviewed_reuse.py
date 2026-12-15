"""Read-only synthetic pilot: reviewed extraction, never execution authority."""
from orchestrator_v1.core.review_receipt import validate_receipt,content_digest,proposal_fingerprint,canonical_digest
from jarvis_v1 import research_review as rr,service_delegation as sd
from jarvis_v1.cache_pilot.persistent_candidate_cache import canonical,digest

def read_reviewed(svc,cache,store,secret,state,source_id,prompt):
    try:
        def snapshot():
            r=svc.queue.get(source_id)
            if r["state"]!="PROPOSAL_ACCEPTED" or r["action"]!="research_extraction" or r["approval_effect"]!="ACCEPT_ONLY":raise ValueError("state")
            svc.queue._check_proposal_integrity(r)
            receipt=r["review_receipt"];validate_receipt(receipt)
            if receipt["task_id"]!=source_id or receipt["verdict"]!="APPROVE" or receipt["review_kind"]!="PRINCIPAL" or receipt["content_digest"]!=content_digest(rr.content_from_record(r)) or receipt["proposal_fingerprint"]!=proposal_fingerprint(r):raise ValueError("receipt")
            if set(receipt["criteria_results"])!=set(rr.ACCEPTANCE_CRITERIA):raise ValueError("criteria")
            if r["proposal_decision"]["receipt_digest"]!=receipt["receipt_digest"]:raise ValueError("decision")
            events=[e for e in svc.ledger.read_for_task(source_id) if e["event_type"]=="APPROVAL_GRANTED" and e["payload"].get("receipt_digest")==receipt["receipt_digest"] and e["payload"].get("execution_authorized") is False]
            if len(events)!=1:raise ValueError("ledger")
            raw=canonical(r["action_params"]["extraction"]).decode("utf-8")
            kind="reviewed-fixture:"+digest([source_id,receipt["receipt_digest"],prompt,raw])
            p=sd.admit_from_delegation(store,secret,queue=svc.queue,kinds=[kind])
            if not p.task_id or p.task_id==source_id or p.service_id!="cache-destination" or p.tenant_id!=r["manifest"]["tenant_id"] or p.issued_by!=r["manifest"]["created_by"] or state.stopped():raise PermissionError("scope")
            p.check()
            return canonical_digest(r),p.delegation_id,raw
        before=snapshot()
        raw=cache.get(prompt)
        if raw!=before[2] or snapshot()!=before:return None
        return raw
    except Exception:return None
