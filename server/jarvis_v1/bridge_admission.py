"""Agent Bridge protocol-v2 admission (Operational Integration Gate 01). DEFAULT OFF: nothing imports this unless an operator
constructs LocalAgentBridgeV1(admission=GuardedAdmission(...)).

Consolidates, with unchanged behaviour, three isolated candidates:
  AGENT_BRIDGE_SECURITY_03  Admission        per-agent HMAC keys, agent bound into the signed payload, persistent replay markers
  AGENT_BRIDGE_SECURITY_06  admit_checked    inventory of the replay directory pinned by an external anchor, published after each admit
  AGENT_BRIDGE_SECURITY_07  admit_delegated  service delegation + canonical claim + STOP state checked before and after admission

Limits carried over (see the Round handoffs): the anchor and the root must be protected by the caller; there is no key
provisioning, rotation or agent-wide suspension; revocation after the final check is not guaranteed; no OS boundary."""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

from orchestrator_v1.core.identity_lock import IdentityLock

_AGENT_RE = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_NONCE_RE = re.compile(r"[a-zA-Z0-9_-]{16,128}")
_SIG_RE = re.compile(r"[0-9a-f]{64}")
MARKER_BODY = b"RESERVED_NO_REPLAY"


def payload(agent, method, path, timestamp, nonce, body):
    """Canonical signed bytes. The agent identity is part of the payload (the v1 canonical form omitted bridge_id)."""
    return json.dumps(["NEXUS-BRIDGE-2", agent, method, path, timestamp, nonce, hashlib.sha256(body).hexdigest()],
                      separators=(",", ":"), ensure_ascii=True).encode()


class Admission:
    def __init__(self, root, keys, clock):
        self.root = Path(root)
        self.keys = dict(keys)
        self.clock = clock
        if not self.root.is_dir():
            raise PermissionError("missing provisioned state")
        if (not self.keys or any(not isinstance(k, bytes) or len(k) < 32 for k in self.keys.values())
                or len(set(self.keys.values())) != len(self.keys)):
            raise PermissionError("keys")

    def _key(self, agent):
        key = self.keys.get(agent)
        if key is None:
            raise PermissionError("identity")
        return key

    def verify(self, *, agent, method, path, timestamp, nonce, body, signature):
        if not isinstance(agent, str) or not _AGENT_RE.fullmatch(agent):
            raise PermissionError("identity")
        if method != "POST" or not isinstance(path, str) or len(path) > 256 or not isinstance(body, bytes) or len(body) > 1048576:
            raise PermissionError("scope")
        if type(timestamp) != int or not isinstance(nonce, str) or not _NONCE_RE.fullmatch(nonce):
            raise PermissionError("format")
        if not isinstance(signature, str) or not _SIG_RE.fullmatch(signature):
            raise PermissionError("signature")
        expected = hmac.new(self._key(agent), payload(agent, method, path, timestamp, nonce, body), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise PermissionError("signature")
        with IdentityLock(self.root / "admission.lock", timeout=3, label="bridge-auth"):
            if abs(int(self.clock()) - timestamp) > 60:
                raise PermissionError("stale")
            marker = self.root / (hashlib.sha256(json.dumps([agent, nonce], separators=(",", ":")).encode()).hexdigest() + ".used")
            try:
                with marker.open("xb") as handle:                      # exclusive create = the replay reservation, across processes
                    handle.write(MARKER_BODY)
                    handle.flush()
                    os.fsync(handle.fileno())
            except FileExistsError:
                raise PermissionError("replay")
        return True


def inventory(root):
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise PermissionError("root")
    entries = {}
    for marker in sorted(root.glob("*.used")):
        if marker.is_symlink() or not marker.is_file():
            raise PermissionError("marker type")
        data = marker.read_bytes()
        if data != MARKER_BODY:
            raise PermissionError("marker corruption")
        entries[marker.name] = hashlib.sha256(data).hexdigest()
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def admit_checked(admission, anchor, **request):
    """`anchor` is a trusted service-owned file OUTSIDE the replay directory holding the expected inventory digest."""
    root = admission.root.resolve()
    if hasattr(anchor, "expected"):                                  # ProtectedAnchor (bridge_credentials): distinct perimeter + witness
        return _admit_protected(admission, anchor, root, request)
    anchor = Path(anchor).resolve()
    if anchor == root or root in anchor.parents:
        raise PermissionError("anchor location")
    with IdentityLock(anchor.with_suffix(".guard"), timeout=3, label="bridge-integrity"):
        if anchor.read_text(encoding="ascii") != inventory(root):
            raise PermissionError("inventory mismatch")
        if not admission.verify(**request):
            raise PermissionError("admission")
        # No successful return before the anchor is republished; a crash in between blocks every later admission (fail closed).
        pending = anchor.with_suffix(".pending")
        with pending.open("x", encoding="ascii") as handle:
            handle.write(inventory(root))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(pending, anchor)
        return True


def _admit_protected(admission, anchor, root, request):
    if anchor.root != root:
        raise PermissionError("anchor root")
    with IdentityLock(anchor.guard_path, timeout=3, label="bridge-integrity"):
        if anchor.expected() != inventory(root):
            raise PermissionError("inventory mismatch")
        if not admission.verify(**request):
            raise PermissionError("admission")
        anchor.publish(inventory(root))          # a crash before this completes blocks every later admission (fail closed)
        return True


class GuardedAdmission:
    """Adapter handed to LocalAgentBridgeV1(admission=...): maps its bridge_id to the v2 agent id."""

    def __init__(self, admission, anchor):
        self.admission = admission
        self.anchor = anchor if hasattr(anchor, "expected") else Path(anchor)

    def __call__(self, *, bridge_id, method, path, timestamp, nonce, body, signature):
        return admit_checked(self.admission, self.anchor, agent=bridge_id, method=method, path=path,
                             timestamp=timestamp, nonce=nonce, body=body, signature=signature)


def request_kind(request):
    """The delegated scope of one exact request: digest of everything that is signed (the signature itself excluded)."""
    return "bridge-fixture:" + hashlib.sha256(payload(**{k: v for k, v in request.items() if k != "signature"})).hexdigest()


def admit_delegated(admission, anchor, store, queue, state, secret, task_id, request):
    """True only if a live service delegation bound to this agent, this task's canonical claim and this exact request survives
    BEFORE and AFTER the guarded admission and the protective state is RUN. Any error (including injected revocation) = False."""
    from jarvis_v1 import service_delegation as sd
    try:
        def check():
            principal = sd.admit_from_delegation(store, secret, queue=queue, kinds=[request_kind(request)])
            if (principal.service_id != "bridge-" + request["agent"] or principal.task_id != task_id or not task_id
                    or state.stopped()):
                raise PermissionError("scope")
            principal.check()
            return principal.delegation_id
        before = check()
        if not admit_checked(admission, anchor, **request):
            return False
        return check() == before
    except Exception:
        return False
