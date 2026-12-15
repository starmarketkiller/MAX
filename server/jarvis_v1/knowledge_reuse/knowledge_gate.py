"""Read-only fixture gate; not authorization or freshness attestation."""
import hashlib,json
from knowledge.evidence_engine import STATUSES,STRENGTHS

def fingerprint(claim):
    return hashlib.sha256(json.dumps(claim,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def assess(claims,required):
    try:
        if not required or not isinstance(required,dict):return "REVALIDATE"
        index={}
        for c in claims:
            k=c["claim_id"]
            if k in index:return "REVALIDATE"
            index[k]=c
        for k,pin in required.items():
            c=index.get(k)
            if c is None:return "REVALIDATE"
            if c["evidence_status"] in ("invalidated","conflicting") or c["evidence_strength"]=="invalid":return "BLOCKED"
            if c["evidence_status"] not in STATUSES or c["evidence_strength"] not in STRENGTHS:return "REVALIDATE"
            if c["evidence_status"]!="supported" or c["evidence_strength"]!="strong" or not c["evidence_links"] or fingerprint(c)!=pin:return "REVALIDATE"
        return "CANDIDATE_ONLY"
    except Exception:return "REVALIDATE"
