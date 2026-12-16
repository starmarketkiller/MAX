"""TC-05 / B - composition of the EXISTING per-agent bridge identity stack into a bridge admission. Opt-in, fail closed. No new store, key format or secret.

Reuses unchanged: BridgeKeyring (per-agent keys, owner-session-only issue/rotate/suspend, vault at rest), VaultAdmission (keys resolved from the vault per
request: expiry, rotation and revocation apply at once), ProtectedAnchor + LedgerWitness (replay-store integrity), GuardedAdmission (the adapter
LocalAgentBridgeV1(admission=...) expects). This module only decides WHETHER and HOW they are assembled.

  disabled (default)       -> None: the legacy shared-secret path is untouched (rollback = unset NEXUS_BRIDGE_IDENTITY_V2).
  enabled, complete        -> GuardedAdmission. LocalAgentBridgeV1 then NEVER consults the shared secret (no downgrade).
  enabled, anything wrong  -> DenyAllAdmission: every request is refused with the same 'identity' error, the cause is kept in `.reason` (no path, no secret).

Provisioning is NOT done here: keys are issued ONLY by an authenticated owner session through BridgeKeyring.issue/rotate (the key is shown once and is
never logged, stored in the environment or committed). Activating real identities needs the owner's gate; this module has no way to create one."""
from __future__ import annotations

import time
from pathlib import Path

ENABLE_ENV = "NEXUS_BRIDGE_IDENTITY_V2"
DIR_ENV = "NEXUS_BRIDGE_IDENTITY_DIR"
REPLAY_DIR, VAULT_FILE, ANCHOR_FILE = "replay", "vault.json", "anchor/anchor.bin"


def enabled(value=None):
    import os
    raw = os.environ.get(ENABLE_ENV) if value is None else value
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


class DenyAllAdmission:
    """Fail-closed stand-in used when the identity layer is requested but cannot be assembled. Accepts nothing, never falls back."""

    def __init__(self, reason):
        self.reason = reason

    def __call__(self, **request):
        raise PermissionError("identity")


def build_admission(ledger, *, base_dir=None, backend=None, clock=time.time, enable=None):
    """-> None (disabled) | GuardedAdmission | DenyAllAdmission. Creates NOTHING on disk (provisioning is an explicit owner act)."""
    if not enabled(enable):
        return None
    import os
    raw = base_dir if base_dir is not None else os.environ.get(DIR_ENV)
    if not raw:
        return DenyAllAdmission("NOT_CONFIGURED")
    base = Path(raw)
    replay, vault_path, anchor_path = base / REPLAY_DIR, base / VAULT_FILE, base / ANCHOR_FILE
    if not replay.is_dir() or replay.is_symlink():
        return DenyAllAdmission("MISSING_REPLAY_STORE")
    if not vault_path.is_file():
        return DenyAllAdmission("MISSING_VAULT")
    if not anchor_path.parent.is_dir():
        return DenyAllAdmission("MISSING_ANCHOR_PERIMETER")
    try:
        from jarvis_v1 import credential_vault as cv
        from jarvis_v1.bridge_admission import GuardedAdmission
        from jarvis_v1.bridge_credentials import BridgeKeyring, LedgerWitness, ProtectedAnchor, VaultAdmission
        protection = backend if backend is not None else cv.default_backend()
        keyring = BridgeKeyring(cv.CredentialVault(vault_path, protection))
        anchor = ProtectedAnchor(anchor_path, replay, protection, LedgerWitness(ledger))
        return GuardedAdmission(VaultAdmission(replay, keyring, clock), anchor)
    except Exception:  # noqa: BLE001 - any assembly problem is a refusal, never a fallback
        return DenyAllAdmission("ASSEMBLY_FAILED")


def state_of(admission):
    return "DISABLED" if admission is None else ("DENY_ALL:" + admission.reason if isinstance(admission, DenyAllAdmission) else "ENABLED")


def config_witness(ledger, admission):
    """One canonical event per start: whether per-agent identities are in force. Booleans/enums only."""
    return ledger.append("TOOL_USED", None, {"tool": "bridge_identity_config", "state": state_of(admission), "per_agent_identity": admission is not None
                                              and not isinstance(admission, DenyAllAdmission)}, actor="bridge_identity")
