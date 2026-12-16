"""Operational Gate 02 / Decision 1 - individual bridge credentials and an integrity anchor in a distinct perimeter.

REUSES (no new secret store, no new registry): `credential_vault.CredentialVault` (DPAPI at rest, entries, leases, expiry, revocation, owner-only
issuance), `service_delegation` owner-session check, `EventLedger` as a second witness. DEFAULT OFF: nothing in production imports this module.

What it adds
  BridgeKeyring     one random key PER AGENT, issued/rotated/suspended only by an authenticated owner session, held in the vault, never in the
                    environment or in a shared global secret. Expiry <= vault MAX_ENTRY_TTL_S; revocation is immediate (leases die with the entry).
  VaultAdmission    the existing `Admission` with keys resolved from the vault per request (lease reuse), so revocation/rotation/expiry apply at once.
  ProtectedAnchor   the replay-inventory anchor held in a DIFFERENT perimeter from the replay store: DPAPI-protected, bound to its own path,
                    generation-numbered, and witnessed by a second store (the EventLedger). Rolling back ONE of {replay store, anchor, witness}
                    is detected and blocks every admission (fail closed).

What it does NOT do (declared): a privileged attacker who can rewrite the replay store, the anchor file AND the ledger consistently is not
stopped by DPAPI, checksums or local ACLs - that needs a witness outside this account (owner-held digest, another machine, TPM/HSM). The
`Witness` interface is the plug-in point; `LedgerWitness` is only a second LOCAL store. Keys have no overlap window on rotation. Vault leases are
not pruned. No OS isolation."""
import hashlib
import os
import threading
import time
import secrets
from pathlib import Path

from jarvis_v1 import credential_vault as cv
from jarvis_v1 import principal_admission as pa
from jarvis_v1 import service_delegation as sd
from jarvis_v1.bridge_admission import Admission, _AGENT_RE
from orchestrator_v1.core.identity_lock import IdentityLock
from jarvis_v1.bridge_witness import ReceiptChainCore

CAPABILITY = "bridge-sign"
VERIFY_MISSION = "bridge-verify"
LEASE_TTL_S = 60.0
LEASE_USES = cv.MAX_USES
ANCHOR_TASK = "bridge-anchor"
ANCHOR_EVENT = "BRIDGE_ANCHOR_COMMITTED"      # Gate 03 / D2: dedicated type, added additively to NEXUS_EVENT_V1
LEGACY_ANCHOR_EVENT = "TOOL_USED"             # Gate 02 shape (payload kind=bridge_anchor): still READ, never written again
ANCHOR_ACTOR = "bridge_anchor"
ANCHOR_REASONS = ("initialise", "publish", "recover")
_HEX64 = __import__("re").compile(r"[0-9a-f]{64}")
_ANCHOR_KEYS = frozenset({"generation", "digest", "anchor_id", "reason", "by", "dedupe_key", "actor"})
_LEGACY_KEYS = frozenset({"kind", "generation", "digest", "dedupe_key", "actor", "note"})
KEY_BYTES = 48


def _service(agent):
    if not isinstance(agent, str) or not _AGENT_RE.fullmatch(agent):
        raise PermissionError("identity")
    return "bridge-" + agent


class BridgeKeyring:
    """Owner-controlled lifecycle of the per-agent signing keys. The key is returned ONCE by issue()/rotate(); the vault keeps it protected."""

    def __init__(self, vault):
        if not isinstance(vault, cv.CredentialVault):
            raise TypeError("a CredentialVault is required")
        self.vault = vault

    def active_entries(self, agent, now=None):
        t = time.time() if now is None else now
        service = _service(agent)
        return [e["entry_id"] for e in self.vault.describe()["entries"]
                if e["service_id"] == service and e["revoked"] is False and e["expires_at"] > t]

    def issue(self, owner, agent, ttl_s):
        key = secrets.token_hex(KEY_BYTES)
        entry_id = self.vault.deposit(owner, service_id=_service(agent), capabilities=[CAPABILITY], secret=key, ttl_s=ttl_s)
        return entry_id, key

    @staticmethod
    def _owner(owner):
        """Checked UP FRONT, so a non-owner is refused even when there is nothing to revoke (no silent no-op)."""
        try:
            sd._require_owner_session(owner, time.time())
        except pa.AdmissionDenied as exc:
            raise cv.VaultDenied(exc.reason)

    def rotate(self, owner, agent, ttl_s):
        """New key first, then the old entries are revoked; if the issue fails nothing is revoked. No overlap window."""
        self._owner(owner)
        old = self.active_entries(agent)
        entry_id, key = self.issue(owner, agent, ttl_s)
        for previous in old:
            self.vault.revoke(owner, previous)
        return entry_id, key

    def suspend(self, owner, agent):
        """Agent-wide suspension: every active key of this agent is revoked at once."""
        self._owner(owner)
        revoked = 0
        for entry_id in self.active_entries(agent):
            revoked += bool(self.vault.revoke(owner, entry_id))
        return revoked


class VaultAdmission(Admission):
    """`Admission` whose keys come from the vault on every request. A denial of any kind is reported as the same 'identity' error."""

    def __init__(self, root, keyring, clock):
        self.root = Path(root)
        self.keys = {}
        self.clock = clock
        self.keyring = keyring
        self._leases = {}
        self._guard = threading.Lock()
        if not self.root.is_dir():
            raise PermissionError("missing provisioned state")

    def _reveal(self, agent):
        lease = self._leases.get(agent)
        if lease is not None:
            try:
                return lease.reveal(mission_id=VERIFY_MISSION, capability=CAPABILITY)
            except cv.VaultDenied:
                self._leases.pop(agent, None)
        lease = self.keyring.vault.lease(service_id=_service(agent), capability=CAPABILITY, mission_id=VERIFY_MISSION,
                                         ttl_s=LEASE_TTL_S, max_uses=LEASE_USES)
        secret = lease.reveal(mission_id=VERIFY_MISSION, capability=CAPABILITY)
        self._leases[agent] = lease
        return secret

    def _key(self, agent):
        try:
            with self._guard:
                key = bytes.fromhex(self._reveal(agent))
        except (cv.VaultDenied, ValueError):
            raise PermissionError("identity")
        if len(key) < 32:
            raise PermissionError("identity")
        return key


class Witness:
    """Second, independent record of (generation, digest). Implement this with a store OUTSIDE the account's reach for real rollback resistance."""

    def record(self, generation, digest, note=None):  # pragma: no cover - interface
        raise NotImplementedError

    def latest(self):  # pragma: no cover - interface
        raise NotImplementedError


class ReceiptChainWitness(ReceiptChainCore, Witness):
    """Hash-chained receipts + an owner-held pin (see bridge_witness). Implements the Witness interface; the pin is what gives freshness outside the account."""


def anchor_dedupe_key(anchor_id, generation):
    return "anchor-%s-%d" % (anchor_id[:16], generation)


def anchor_payload_ok(payload, anchor_id=None):
    """Strict whitelist (no free text, so no credential can ride along). Provenance: actor is the anchor and the idempotency key is
    derived from (anchor, generation), so a replayed or hand-written event with another key is refused."""
    try:
        if not isinstance(payload, dict) or set(payload) != _ANCHOR_KEYS:
            return False
        generation = payload["generation"]
        if type(generation) is not int or generation < 1:
            return False
        for name in ("digest", "anchor_id"):
            if not isinstance(payload[name], str) or not _HEX64.fullmatch(payload[name]):
                return False
        if payload["reason"] not in ANCHOR_REASONS or payload["actor"] != ANCHOR_ACTOR:
            return False
        if not isinstance(payload["by"], str) or (payload["by"] and not _HEX64.fullmatch(payload["by"])):
            return False
        if payload["dedupe_key"] != anchor_dedupe_key(payload["anchor_id"], generation):
            return False
        return anchor_id is None or payload["anchor_id"] == anchor_id
    except Exception:
        return False


def _legacy_ok(payload):
    return (isinstance(payload, dict) and set(payload) <= _LEGACY_KEYS and payload.get("kind") == "bridge_anchor"
            and payload.get("actor") == ANCHOR_ACTOR and type(payload.get("generation")) is int and payload["generation"] >= 1
            and isinstance(payload.get("digest"), str) and bool(_HEX64.fullmatch(payload["digest"])))


class LedgerWitness(Witness):
    """Second LOCAL record in the ledger. Bound to ONE anchor (anchor_id) by ProtectedAnchor. Events that fail the strict shape, carry another
    actor/anchor, or sit under another task are IGNORED and counted in `rejected` (never trusted, never silently accepted)."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.anchor_id = None
        self.rejected = 0

    def bind(self, anchor_id):
        if not isinstance(anchor_id, str) or not _HEX64.fullmatch(anchor_id):
            raise ValueError("anchor id")
        if self.anchor_id not in (None, anchor_id):
            raise PermissionError("witness already bound to another anchor")
        self.anchor_id = anchor_id

    def record(self, generation, digest, reason="publish", by=""):
        if self.anchor_id is None:
            raise PermissionError("witness not bound")
        payload = {"generation": generation, "digest": digest, "anchor_id": self.anchor_id, "reason": reason, "by": by,
                   "actor": ANCHOR_ACTOR, "dedupe_key": anchor_dedupe_key(self.anchor_id, generation)}
        body = {k: v for k, v in payload.items() if k not in ("actor", "dedupe_key")}
        if not anchor_payload_ok(payload, self.anchor_id):
            raise ValueError("anchor event payload")
        self.ledger.append_once(ANCHOR_EVENT, ANCHOR_TASK, body, actor=ANCHOR_ACTOR, dedupe_key=payload["dedupe_key"])

    def latest(self):
        if self.anchor_id is None:
            raise PermissionError("witness not bound")
        best, self.rejected = None, 0
        for event in self.ledger.read_for_task(ANCHOR_TASK):
            kind, payload = event.get("event_type"), event.get("payload")
            if kind == ANCHOR_EVENT:
                ok = anchor_payload_ok(payload, self.anchor_id)
            elif kind == LEGACY_ANCHOR_EVENT and isinstance(payload, dict) and payload.get("kind") == "bridge_anchor":
                ok = _legacy_ok(payload)
            else:
                continue
            if not ok:
                self.rejected += 1
                continue
            if best is None or payload["generation"] > best[0]:
                best = (payload["generation"], payload["digest"])
        return best


def open_vault_keyring(vault_path, backend=None):
    """The ONE place a bridge identity module obtains the vault-backed keyring (TC-06). Callers outside this module must not name or
    construct the credential vault (test_recomposition_credential_vault). -> (BridgeKeyring, protection backend)."""
    protection = backend if backend is not None else cv.default_backend()
    return BridgeKeyring(cv.CredentialVault(vault_path, protection)), protection


class ProtectedAnchor:
    """Expected replay-inventory digest, protected at rest, generation-numbered, witnessed elsewhere. Lives outside the replay root."""

    def __init__(self, path, root, backend, witness):
        self.path = Path(path).resolve()
        self.root = Path(root).resolve()
        if self.path.parent == self.root or self.root in self.path.parents or self.path == self.root:
            raise PermissionError("anchor location")
        if not isinstance(backend, cv.ProtectionBackend) or not isinstance(witness, Witness):
            raise TypeError("backend/witness")
        self.backend = backend
        self.witness = witness
        self.anchor_id = hashlib.sha256(b"nexus-bridge-anchor-id|" + str(self.path).encode()).hexdigest()
        if hasattr(witness, "bind"):
            witness.bind(self.anchor_id)
        self.guard_path = self.path.with_suffix(".guard")
        self._entropy = hashlib.sha256(b"nexus-bridge-anchor|" + str(self.path).encode()).digest()

    def _read(self):
        try:
            blob = self.path.read_bytes()
            data = self.backend.unprotect(blob, self._entropy).decode("ascii")
            generation, digest = data.split(":", 1)
            generation = int(generation)
        except Exception:
            raise PermissionError("anchor unreadable")
        if generation < 1 or len(digest) != 64:
            raise PermissionError("anchor malformed")
        return generation, digest

    def _write(self, generation, digest):
        pending = self.path.with_suffix(".pending")
        with pending.open("xb") as handle:
            handle.write(self.backend.protect(("%d:%s" % (generation, digest)).encode("ascii"), self._entropy))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(pending, self.path)

    @staticmethod
    def _who(owner):
        """Owner reference for the audit trail: a digest, never the identity string itself."""
        return hashlib.sha256(b"nexus-bridge-anchor-by|" + str(owner.subject).encode()).hexdigest()

    def expected(self):
        """The digest the replay store must have. Anchor and witness must agree on (generation, digest) or nothing is admitted."""
        state = self._read()
        if self.witness.latest() != state:
            raise PermissionError("anchor witness mismatch")
        return state[1]

    def publish(self, digest):
        """Called under the admission guard after a successful admit. File first, witness second: a crash between them blocks (fail closed)."""
        generation, _ = self._read()
        self._write(generation + 1, digest)
        self.witness.record(generation + 1, digest, reason="publish")

    def initialise(self, owner, digest):
        self._owner(owner)
        with IdentityLock(self.guard_path, timeout=3, label="bridge-anchor-init"):
            if self.path.exists() or self.witness.latest() is not None:
                raise PermissionError("already initialised")
            self._write(1, digest)
            self.witness.record(1, digest, reason="initialise", by=self._who(owner))

    def recover(self, owner, digest):
        """Owner-authorised acceptance of the CURRENT replay state after an interrupted publication. Logged in the witness; never automatic."""
        self._owner(owner)
        with IdentityLock(self.guard_path, timeout=3, label="bridge-anchor-recover"):
            seen = []
            for reader in (self._read, self.witness.latest):
                try:
                    state = reader()
                    if state:
                        seen.append(state[0])
                except PermissionError:
                    pass
            generation = (max(seen) if seen else 0) + 1
            self._write(generation, digest)
            self.witness.record(generation, digest, reason="recover", by=self._who(owner))

    @staticmethod
    def _owner(owner):
        try:
            sd._require_owner_session(owner, time.time())
        except pa.AdmissionDenied as exc:
            raise PermissionError("owner required: %s" % exc.reason)
