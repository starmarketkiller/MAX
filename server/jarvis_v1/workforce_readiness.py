"""CW03 composition preparation. No listener, scheduler, model or cloud call.

Uses CW02's API and TC08's deadline/Bridge-v2/keyring machinery unchanged.
All host admission and external GitHub credential gates default closed.
ASGI https metadata is NOT a TLS or host trust attestation.
"""
import hashlib
import hmac
import json

from jarvis_v1.workforce_access import AccessError, READ, BLOCK, WorkforceAccess, digest
from jarvis_v1.bridge_admission import GuardedAdmission, payload
from jarvis_v1.bridge_credentials import ProtectedAnchor, VaultAdmission
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1

READER_PATH = "/api/workforce/v1/reader"


class TC08WorkforceAccess(WorkforceAccess):
    """Only the WAIT adapter differs; the original TC08 helper owns semantics."""
    def __init__(self, orchestrator, delegations, **kwargs):
        super().__init__(orchestrator.queue, orchestrator.ledger, delegations, **kwargs)
        self.orchestrator = orchestrator

    def block(self, credential, task_id, *, reason, needs):
        with self._admit(credential, BLOCK, finish_check=False) as p, self.queue._write_transaction():
            self._task(p, task_id)
            if p.task_id != task_id:
                raise AccessError("LIVE_TASK_BOUND_DELEGATION_REQUIRED")
            # Not accepted from HTTP or invented here: same task/parent plan
            # and parsing semantics as TC08. Missing/malformed stays unbounded.
            until = self.orchestrator._wait_deadline(task_id) if reason == "RESOURCE" else None
            try:
                return NonBlockingPolicy(self.queue, self.ledger).block(task_id, reason, needs, until=until)
            except ValueError:
                raise AccessError("INVALID_BLOCK", 422) from None


def resource_wait_preflight(orchestrator):
    """Local integration diagnostic, not an admission authority or migration.

    Existing CW02 blocks cannot be silently amended: block() is idempotent
    and their task-bound delegation is no longer active. Report them before
    any future host/dispatcher activation; never run evaluate() here.
    """
    findings = []
    for record in orchestrator.queue.list_all():
        block = record.get("block") or {}
        if record.get("state") != "BLOCKED" or block.get("reason") != "RESOURCE":
            continue
        expected = orchestrator._wait_deadline(record["task_id"])
        actual = block.get("until")
        if expected is not None and actual != expected:
            findings.append({"task_id": record["task_id"], "code": "RESOURCE_WAIT_RECONCILIATION_REQUIRED"})
    return {"requires_reconciliation": bool(findings), "findings": findings, "modified": False}


def next_mission_observation(access, credential):
    """Advisory selection from canonical context. NEVER submits or claims.

    Identical scheduling state produces the same digest across sessions;
    no clock-based replay or new branch is generated for an unchanged block.
    """
    context = access.context(credential)
    rank = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
    candidates = sorted((t for t in context["tasks"] if t["runnable_observation"]),
                        key=lambda t: (rank.get(t["priority"], 4), t["task_id"]))
    state = [{k: t[k] for k in ("task_id", "state", "priority", "dependencies", "claim", "block")}
             for t in sorted(context["tasks"], key=lambda t: t["task_id"])]
    return {"status": "NEXT_MISSION_AVAILABLE" if candidates else "WAIT_FOR_VERIFIED_CHANGE",
            "next_task_id": candidates[0]["task_id"] if candidates else None,
            "scheduling_digest": digest(state), "claim_issued": False, "execution_authorized": False}


def _read_operation(body):
    if not isinstance(body, dict):
        raise AccessError("INVALID_READER_ENVELOPE", 422)
    if body.get("op") == "context" and set(body) == {"op"}:
        return "context", {}
    if body.get("op") == "source" and set(body) == {"op", "source_id", "offset", "limit"}:
        return "source", {k: body[k] for k in ("source_id", "offset", "limit")}
    raise AccessError("READ_OPERATION_ONLY", 422)


def signed_read_headers(agent, key, body, *, timestamp, nonce):
    """Offline request preparation using the ORIGINAL Bridge-v2 payload.

    Does not add an Authorization header, obtain credentials, send requests
    or log its return value. Callers must never persist these headers.
    """
    _read_operation(body)
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("per-agent signing key required")
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
    signed = payload(agent, "POST", READER_PATH, timestamp, nonce, raw)
    return raw, {"X-Nexus-Bridge-Id": agent, "X-Nexus-Bridge-Timestamp": str(timestamp),
                 "X-Nexus-Bridge-Nonce": nonce,
                 "X-Nexus-Bridge-Signature": hmac.new(key, signed, hashlib.sha256).hexdigest(),
                 "Content-Type": "application/json"}


def build_reader_app(access, bridge, *, allowed_agents=(), github_readonly=lambda agent: False):
    """One read-only POST envelope, no original mutation routes or docs mount.

    POST is required by the existing v2 admission contract. It changes only
    security replay/audit state; source/task reads never execute a mission.
    `github_readonly` must be a HOST verifier of complete external credential
    controls, never a request flag. Its production provenance is unqualified.
    """
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    allowed = frozenset(allowed_agents)
    private = {"Cache-Control": "no-store", "Pragma": "no-cache"}

    def ready_bridge():
        if (not isinstance(bridge, LocalAgentBridgeV1)
                or bridge.queue is not access.queue or bridge.ledger is not access.ledger
                or bridge.require_authenticated_identity is not True
                or not isinstance(bridge.admission, GuardedAdmission)
                or not isinstance(bridge.admission.admission, VaultAdmission)
                or not isinstance(bridge.admission.anchor, ProtectedAnchor)):
            raise AccessError("QUALIFIED_V2_CONFIGURATION_REQUIRED", 503)

    def identity(credential, agent):
        with access._admit(credential, READ) as p:
            if p.service_id != "bridge-" + agent:
                raise AccessError("SIGNER_DELEGATION_MISMATCH")
            record = access.delegations.load().get(p.delegation_id, {})
            kinds = record.get("kinds")
            permitted = {READ} | {s.kind for s in access.sources.values()}
            if not isinstance(kinds, list) or not set(kinds) <= permitted or record.get("alternative_paths"):
                raise AccessError("READER_CREDENTIAL_TOO_BROAD")

    def external_gate(agent):
        try:
            okay = github_readonly(agent) is True
        except Exception:
            okay = False
        if not okay:
            raise AccessError("EXTERNAL_GITHUB_CREDENTIALS_UNVERIFIED", 503)

    def strict_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    @app.post(READER_PATH)
    async def reader(request: Request):
        try:
            if request.scope.get("scheme") != "https":
                raise AccessError("HTTPS_REQUIRED", 426)
            if request.scope.get("query_string"):
                raise AccessError("QUERY_NOT_ALLOWED_USE_SIGNED_BODY", 422)
            ready_bridge()
            agent = request.headers.get("X-Nexus-Bridge-Id", "")
            if agent not in allowed:
                raise AccessError("AGENT_NOT_ALLOWED")
            auth = request.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or len(auth) > 1024:
                raise AccessError("CREDENTIAL_REQUIRED", 401)
            credential = auth[7:]
            identity(credential, agent)
            external_gate(agent)
            raw = b""
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > 16000:
                    raise AccessError("READER_ENVELOPE_TOO_LARGE", 413)
            try:
                body = json.loads(raw, object_pairs_hook=strict_pairs)
                op, kwargs = _read_operation(body)
            except (ValueError, TypeError):
                raise AccessError("INVALID_READER_ENVELOPE", 422) from None
            admission = bridge.admission.admission
            key_digest = hashlib.sha256(admission._key(agent)).digest()
            bridge.verify_request(bridge_id=agent, method="POST", path=READER_PATH,
                                  timestamp=request.headers.get("X-Nexus-Bridge-Timestamp"),
                                  nonce=request.headers.get("X-Nexus-Bridge-Nonce"), body=raw,
                                  signature=request.headers.get("X-Nexus-Bridge-Signature"))
            result = access.context(credential) if op == "context" else access.source(credential, **kwargs)
            # Check live key rotation/suspension and delegation again before
            # publishing data. This does not recall a response already sent.
            if hashlib.sha256(admission._key(agent)).digest() != key_digest:
                raise AccessError("SIGNING_AUTHORITY_CHANGED")
            identity(credential, agent)
            external_gate(agent)
            return JSONResponse(result, headers=private)
        except AccessError as exc:
            return JSONResponse({"code": exc.code}, status_code=exc.status, headers=private)
        except PermissionError:
            return JSONResponse({"code": "BRIDGE_ADMISSION_DENIED"}, status_code=403, headers=private)
        except Exception:
            return JSONResponse({"code": "READER_UNAVAILABLE"}, status_code=503, headers=private)

    return app
