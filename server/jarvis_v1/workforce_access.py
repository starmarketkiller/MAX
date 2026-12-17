"""CW02: opt-in projection of existing NEXUS state, never a dispatcher.

No listener, model, Git operation or credential issuer. Delegations, queue,
claims, locks, non-blocking policy and event ledger remain canonical.
The host must attest admission separately; default is closed. This does NOT
make DelegationStore resistant to a rollback of its trusted storage.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from jarvis_v1 import service_delegation as sd
from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from jarvis_v1.principal_admission import AdmissionDenied
from jarvis_v1.task_authorization import authorize_task_access
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
from orchestrator_v1.core.identity_lock import IdentityLock

READ = "workforce:read"
WRITE = "workforce:checkpoint"
BLOCK = "workforce:block"
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
SHA = re.compile(r"^[a-f0-9]{64}$")
MAX_SOURCE_BYTES = 1_000_000
MAX_PAGE = 8000
MAX_HISTORY = 64


class AccessError(Exception):
    def __init__(self, code, status=403):
        super().__init__(code)
        self.code, self.status = code, status


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _id(value):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise AccessError("INVALID_IDENTIFIER", 422)
    return value


@dataclass(frozen=True)
class PublishedSource:
    """Host-selected, reviewed/sanitized material only. Never a request path.

    The local integrator supplies the exact path and digest, not a cloud
    caller. Hashing proves byte identity, not privacy or scientific validity.
    """
    source_id: str
    path: Path
    sha256: str
    tenant_id: str

    @property
    def kind(self):
        return "workforce:source:" + self.source_id


class WorkforceAccess:
    def __init__(self, queue, ledger, delegations, *, sources=(),
                 baseline_sha, admission_ready=lambda: False):
        if not isinstance(baseline_sha, str) or not re.fullmatch(r"[a-f0-9]{40}", baseline_sha):
            raise ValueError("exact baseline required")
        self.queue, self.ledger, self.delegations = queue, ledger, delegations
        self.baseline_sha, self.admission_ready = baseline_sha, admission_ready
        self.sources = {}
        for source in sources:
            _id(source.source_id)
            if (source.source_id in self.sources or not SHA.fullmatch(source.sha256)
                    or not Path(source.path).is_absolute()):
                raise ValueError("duplicate or malformed publication")
            self.sources[source.source_id] = source
        if len(self.sources) > 32:
            raise ValueError("publication limit")

    def _ensure_ready(self):
        try:
            ready = self.admission_ready() is True
        except Exception:
            ready = False
        if not ready:
            raise AccessError("HOST_ADMISSION_NOT_ATTESTED", 503)

    @contextmanager
    def _admit(self, credential, kind, *, finish_check=True):
        self._ensure_ready()
        if not self.delegations.path.is_file():
            raise AccessError("AUTHORITY_UNAVAILABLE", 503)
        # Same lock as issue/revoke. Order: delegation -> queue -> ledger.
        # Revocation cannot interleave between authorization and checkpoint write.
        try:
            with IdentityLock(self.delegations._lock_path, timeout=2, label="cw02-delegation"):
                p = sd.admit_from_delegation(self.delegations, credential,
                                             queue=self.queue, kinds=[kind])
                p.check()
                yield p
                self._ensure_ready()
                if finish_check:
                    p.check()
        except AdmissionDenied:
            raise AccessError("DELEGATION_DENIED") from None
        except (OSError, TimeoutError, ValueError, KeyError, TypeError):
            raise AccessError("STATE_UNAVAILABLE", 503) from None

    def _owned(self, p, record):
        if not isinstance(p.issued_by, str) or not p.issued_by.startswith("jarvis:"):
            return False
        if p.task_id is not None and record["task_id"] != p.task_id:
            return False
        scope = resolve_authenticated_scope(p.issued_by[len("jarvis:"):])
        return scope.tenant_id == p.tenant_id and authorize_task_access(self.queue, record, scope).allowed

    def _task(self, p, task_id):
        try:
            record = self.queue.get(_id(task_id))
        except KeyError:
            raise AccessError("TASK_NOT_AUTHORIZED") from None
        if not self._owned(p, record):
            raise AccessError("TASK_NOT_AUTHORIZED")
        return record

    @staticmethod
    def _view(record):
        # No prompt, command, claim token, result text, paths or arbitrary block detail.
        claim, block = record.get("dispatch_claim") or {}, record.get("block") or {}
        return {"task_id": record["task_id"], "state": record["state"],
                "priority": record["priority"], "dependencies": record.get("dependencies", []),
                "claim": {"held": bool(claim), "attempt": record.get("dispatch_attempts", 0),
                          "expires_at": claim.get("lease_expires_at")},
                "block": {"reason": block.get("reason"), "fingerprint": block.get("fingerprint"),
                          "auto_resume": block.get("auto_resume") is True},
                "result": {"available": record.get("result_packet") is not None,
                           "sha256": digest(record["result_packet"]) if record.get("result_packet") is not None else None},
                "checkpoint": record.get("workforce_checkpoints", [])[-1:]}

    def context(self, credential):
        with self._admit(credential, READ) as p:
            snapshot = {r["task_id"]: r for r in self.queue.list_all()}
            records = [r for r in snapshot.values() if self._owned(p, r)]
            permitted = {r["task_id"] for r in records}
            views = [self._view(r) for r in records]
            for view in views:
                dependencies = view["dependencies"]
                view["dependencies"] = [d for d in dependencies if d in permitted]
                view["unavailable_dependencies"] = len(dependencies) - len(view["dependencies"])
                # This is only an observation. Neither a claim nor execution authority.
                record = next(r for r in records if r["task_id"] == view["task_id"])
                delay = record.get("dispatch_next_attempt_at")
                view["runnable_observation"] = (record["state"] == "QUEUED"
                    and not record.get("dispatch_claim") and record.get("approval_effect") != "ACCEPT_ONLY"
                    and (not delay or datetime.fromisoformat(delay) <= datetime.now(timezone.utc))
                    and all(snapshot.get(d, {}).get("state") == "COMPLETED" for d in record.get("dependencies", [])))
            publications = []
            for source in self.sources.values():
                if source.tenant_id != p.tenant_id:
                    continue
                try:
                    sd.admit_from_delegation(self.delegations, credential, queue=self.queue, kinds=[source.kind]).check()
                except AdmissionDenied:
                    continue
                try:
                    self._source_bytes(source)
                    status = "AVAILABLE"
                except (AccessError, OSError):
                    status = "UNAVAILABLE_REBIND_OR_REPAIR_REQUIRED"
                publications.append({"source_id": source.source_id, "sha256": source.sha256, "status": status})
            return {"schema": "NEXUS_WORKFORCE_CONTEXT_V1", "baseline_sha": self.baseline_sha,
                    "service_id": p.service_id, "tasks": views, "sources": publications,
                    "execution_authorized": False, "git_write_available": False}

    def _source_bytes(self, source):
        path = Path(source.path)
        if any(part.is_symlink() or part.is_junction() for part in (path, *path.parents)):
            raise AccessError("SOURCE_LINK_DENIED")
        with path.open("rb") as handle:
            raw = handle.read(MAX_SOURCE_BYTES + 1)
        if len(raw) > MAX_SOURCE_BYTES:
            raise AccessError("SOURCE_TOO_LARGE", 413)
        if hashlib.sha256(raw).hexdigest() != source.sha256:
            raise AccessError("PUBLICATION_CHANGED_REBIND_REQUIRED", 409)
        return raw

    def source(self, credential, source_id, *, offset=0, limit=MAX_PAGE):
        source_id = _id(source_id)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise AccessError("INVALID_PAGE", 422)
        with self._admit(credential, "workforce:source:" + source_id) as p:
            source = self.sources.get(source_id)
            if source is None or source.tenant_id != p.tenant_id:
                raise AccessError("SOURCE_NOT_AUTHORIZED")
            raw = self._source_bytes(source)
            text = raw.decode("utf-8-sig")
            end = min(offset + limit, len(text))
            return {"source_id": source_id, "sha256": source.sha256,
                    "offset": offset, "text": text[offset:end],
                    "next_offset": end if end < len(text) else None,
                    "has_more": end < len(text), "baseline_sha": self.baseline_sha}

    def checkpoint(self, credential, task_id, body):
        """CAS + idempotence in canonical queue; retry repairs the existing ledger.

        No automatic resume, claim issuance, task completion or review decision.
        References only; arbitrary result text/commands are not accepted here.
        """
        required = {"sequence", "previous_digest", "stage", "completed_units", "input_digests", "artifact_ids", "next_agent"}
        if not isinstance(body, dict) or set(body) != required:
            raise AccessError("INVALID_CHECKPOINT", 422)
        try:
            raw = json.dumps(body, allow_nan=False).encode()
            if len(raw) > 16000:
                raise ValueError()
            body = json.loads(raw)
        except (ValueError, TypeError):
            raise AccessError("CHECKPOINT_TOO_LARGE_OR_INVALID", 422) from None
        if type(body["sequence"]) is not int or body["sequence"] < 1:
            raise AccessError("INVALID_SEQUENCE", 422)
        _id(body["stage"])
        if body["previous_digest"] is not None and (not isinstance(body["previous_digest"], str) or not SHA.fullmatch(body["previous_digest"])):
            raise AccessError("INVALID_PREDECESSOR", 422)
        for key in ("completed_units", "artifact_ids"):
            values = body[key]
            if not isinstance(values, list) or len(values) > 32 or any(not isinstance(x, str) for x in values):
                raise AccessError("INVALID_REFERENCES", 422)
            for item in values:
                _id(item)
            if len(set(values)) != len(values):
                raise AccessError("DUPLICATE_REFERENCE", 422)
        inputs = body["input_digests"]
        if not isinstance(inputs, dict) or len(inputs) > 32:
            raise AccessError("INVALID_INPUTS", 422)
        for key, value in inputs.items():
            _id(key)
            if not isinstance(value, str) or not SHA.fullmatch(value):
                raise AccessError("INVALID_INPUT_DIGEST", 422)
        if body["next_agent"] is not None:
            _id(body["next_agent"])
        content_digest = digest(body)
        with self._admit(credential, WRITE) as p, self.queue._write_transaction():
            record = self._task(p, task_id)
            if p.task_id != task_id:
                raise AccessError("LIVE_TASK_BOUND_DELEGATION_REQUIRED")
            for source_id in set(inputs) | set(body["artifact_ids"]):
                source = self.sources.get(source_id)
                if source is None or source.tenant_id != p.tenant_id:
                    raise AccessError("SOURCE_NOT_AUTHORIZED")
                sd.admit_from_delegation(self.delegations, credential, queue=self.queue, kinds=[source.kind]).check()
                self._source_bytes(source)
                if source_id in inputs and inputs[source_id] != source.sha256:
                    raise AccessError("INPUT_PROVENANCE_MISMATCH", 409)
            history = record.get("workforce_checkpoints", [])
            if not isinstance(history, list):
                raise AccessError("CHECKPOINT_STATE_UNAVAILABLE", 503)
            same = next((h for h in history if h["sequence"] == body["sequence"]), None)
            if same is not None:
                if same["digest"] != content_digest:
                    raise AccessError("CHECKPOINT_CONFLICT", 409)
                result = same
            else:
                previous = history[-1] if history else None
                if body["sequence"] != (previous["sequence"] + 1 if previous else 1) or body["previous_digest"] != (previous["digest"] if previous else None):
                    raise AccessError("CHECKPOINT_PRECONDITION_FAILED", 409)
                if len(history) >= MAX_HISTORY:
                    raise AccessError("CHECKPOINT_HISTORY_LIMIT", 409)
                result = {**body, "digest": content_digest, "service_id": p.service_id,
                          "attempt": record["dispatch_attempts"], "baseline_sha": self.baseline_sha}
                self._ensure_ready()
                p.check()
                self.queue.annotate(task_id, workforce_checkpoints=history + [result])
            # Outbox is the queue checkpoint itself; identical retry repairs an interrupted append.
            # No global queue/ledger transaction or power-loss durability is claimed.
            self.ledger.append_once("TOOL_USED", task_id,
                                    {"tool": "workforce_checkpoint", "digest": content_digest,
                                     "sequence": body["sequence"]},
                                    actor="workforce_access", dedupe_key="cw02-" + content_digest)
            return result

    def block(self, credential, task_id, *, reason, needs):
        # BLOCKED intentionally retires the task-bound delegation; do not
        # report the successful block as an authorization failure afterwards.
        with self._admit(credential, BLOCK, finish_check=False) as p, self.queue._write_transaction():
            self._task(p, task_id)
            if p.task_id != task_id:
                raise AccessError("LIVE_TASK_BOUND_DELEGATION_REQUIRED")
            try:
                return NonBlockingPolicy(self.queue, self.ledger).block(task_id, reason, needs)
            except ValueError:
                raise AccessError("INVALID_BLOCK", 422) from None


def build_router(access):
    """Mount explicitly in a qualified host; deliberately NOT mounted in app.py."""
    from fastapi import APIRouter, Body, Header, HTTPException, Query
    from fastapi.responses import JSONResponse
    router = APIRouter(prefix="/api/workforce/v1")
    private = {"Cache-Control": "no-store", "Pragma": "no-cache"}

    def call(auth, method, *args, **kwargs):
        if not isinstance(auth, str) or not auth.startswith("Bearer ") or len(auth) > 1024:
            raise HTTPException(401, detail="CREDENTIAL_REQUIRED", headers=private)
        try:
            return JSONResponse(method(auth[7:], *args, **kwargs), headers=private)
        except AccessError as exc:
            raise HTTPException(exc.status, detail=exc.code, headers=private) from None
        except Exception:
            raise HTTPException(503, detail="STATE_UNAVAILABLE", headers=private) from None

    @router.get("/context")
    def context(authorization: str | None = Header(default=None)):
        return call(authorization, access.context)

    @router.get("/sources/{source_id}")
    def source(source_id: str, offset: int = Query(0, ge=0), limit: int = Query(MAX_PAGE, ge=1, le=MAX_PAGE),
               authorization: str | None = Header(default=None)):
        return call(authorization, access.source, source_id, offset=offset, limit=limit)

    @router.put("/tasks/{task_id}/checkpoint")
    def checkpoint(task_id: str, body: dict = Body(), authorization: str | None = Header(default=None)):
        return call(authorization, access.checkpoint, task_id, body)

    @router.post("/tasks/{task_id}/block")
    def block(task_id: str, body: dict = Body(), authorization: str | None = Header(default=None)):
        if set(body) != {"reason", "needs"}:
            raise HTTPException(422, detail="INVALID_BLOCK")
        return call(authorization, access.block, task_id, **body)

    return router
