"""Internal synthetic-only cache adapter. Trusted server configuration required.
No production endpoint, source grant, or exclusive resource reservation.
"""
from pathlib import Path
from jarvis_v1.principal_admission import AdmittedPrincipal, PROOF_SESSION
from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from orchestrator_v1.core.resource_lease import model_load_allowed
from jarvis_v1.cache_pilot.persistent_candidate_cache import PersistentCandidateCache, digest

class AuthenticatedCandidateCache:
    def __init__(self,root,*,principal,model_digest,verifier_digest,context_digest,seal_key=None,source_id=None,destination=None):
        self._principal=principal
        scope=self._admit()
        self._scope=scope
        namespace=digest([scope.tenant_id,scope.owner])
        self._cache=PersistentCandidateCache(Path(root)/namespace,scope=namespace,
            model_digest=model_digest,verifier_digest=verifier_digest,context_digest=context_digest,seal_key=seal_key,
            extra_binding=[x for x in (source_id,destination) if x is not None])      # F-G1: source and destination are part of every key
        self.storage_authenticated=self._cache.storage_authenticated

    def _admit(self):
        p=self._principal
        if not isinstance(p,AdmittedPrincipal) or p.proof_kind!=PROOF_SESSION:
            raise PermissionError("session required")
        p.check()
        if "coding_accelerator" not in p.requested_kinds:
            raise PermissionError("cache scope required")
        scope=resolve_authenticated_scope(p.subject_id)
        if scope.owner!=p.subject or scope.tenant_id!=p.tenant_id:
            raise PermissionError("scope mismatch")
        if hasattr(self,"_scope") and scope!=self._scope:
            raise PermissionError("scope changed")
        return scope

    def _guard(self):
        self._admit()
        allowed,reason=model_load_allowed()
        return allowed is True and reason!="LEASE_DISABLED_BY_OPERATOR"

    def get(self,prompt):
        if not self._guard(): return None
        raw=self._cache.get(prompt)
        return raw if self._guard() else None

    def put(self,prompt,raw):
        if not self._guard(): return False
        return self._cache.put(prompt,raw)

    def discard(self,prompt):
        return self._cache.discard(prompt)
