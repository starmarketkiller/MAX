"""Execute only the reviewed, exact pilot verifier bytes; no arbitrary skill loading.
All artifact inputs are admitted bytes supplied by a trusted caller.
"""
import hashlib
VERIFIER_PIN="358fafc5565d8e6ec3c0e0ae9597d7b4409b2ea7a5aa451eae0774fc1512beb1"
def qualify(verifier_bytes,manifest,digest,allowed,payloads):
    def blocked(reason):
        return dict(status="BLOCKED",reason=reason,execution_authorized=False,import_authorized=False)
    if not isinstance(verifier_bytes,bytes) or len(verifier_bytes)>65536 or hashlib.sha256(verifier_bytes).hexdigest()!=VERIFIER_PIN:
        return blocked("VERIFIER_PIN")
    try:
        # Compile exactly the bytes checked, never reopen a script pathname.
        ns={"__name__":"pinned_knowledge_verifier"}
        exec(compile(verifier_bytes,"<pinned-knowledge-verifier>","exec"),ns)
        result=ns["verify"](manifest,digest,allowed,payloads)
        return dict(status=result["status"],reason=result["reason"],files=result.get("files",0),
                    verifier_sha256=VERIFIER_PIN,execution_authorized=False,import_authorized=False,
                    independent_review=False,scientific_validation=False)
    except Exception:
        return blocked("VERIFIER_ERROR")
