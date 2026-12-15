"""Operational Gate 03 / D1 - a witness that can stand in a DIFFERENT security domain: hash-chained receipts + an owner-held pin.

Why: a second file under the same account (Gate 02 LedgerWitness) cannot stop a privileged, consistent rollback. Neither can DPAPI, checksums
or a TPM-bound key on their own: an old, validly signed state stays valid. What stops it is FRESHNESS held somewhere the attacker's account
does not reach. This module makes that possible without a service: every publication appends a receipt linked to the previous one; the owner
keeps the LAST receipt string OFF this account (paper, password manager, another machine, a remote NEXUS node) and presents it as the `pin`.
A chain that is shorter than the pin, or whose receipt at the pinned generation differs, is refused (fail closed).

Declared limits: with no pin the chain only detects partial tampering (it can be rebuilt by a consistent rewrite); the pin is only as fresh as
the last time the owner copied it (rollbacks to a state NEWER than the pin are not detected); a TPM-signed receipt (Platform Crypto Provider
works for a standard user on this PC) can be added through `signer`, which proves WHICH device wrote a receipt, not how fresh it is."""
import hashlib
import json
import os
import re
from pathlib import Path

from orchestrator_v1.core.identity_lock import IdentityLock

_HEX = re.compile(r"[0-9a-f]{64}")
RECEIPT_RE = re.compile(r"^NXW1:(\d{1,9}):([0-9a-f]{64})$")           # NXW1:<generation>:<receipt hash>


def _receipt_hash(generation, digest, prev):
    body = json.dumps({"g": generation, "d": digest, "p": prev}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(b"nexus-witness-v1|" + body.encode("utf-8")).hexdigest()


class ReceiptChainCore:                       # pure chain logic; the Witness subclass lives in bridge_credentials (static isolation rule stays strict)
    def __init__(self, path, *, pin=None, signer=None):
        self.path = Path(path)
        self.guard = self.path.with_suffix(".guard")
        self.signer = signer                      # optional callable(bytes) -> bytes (e.g. TPM sign); recorded, not trusted for freshness
        self.pin = None
        if pin is not None:
            self.set_pin(pin)

    # ------------------------------------------------------------------ owner-held pin
    def set_pin(self, receipt):
        match = RECEIPT_RE.match(receipt) if isinstance(receipt, str) else None
        if not match:
            raise ValueError("receipt syntax")
        self.pin = (int(match.group(1)), match.group(2))

    def export_receipt(self):
        """The string the owner must store OFF this account after publications."""
        chain = self._chain()
        if not chain:
            return None
        last = chain[-1]
        return "NXW1:%d:%s" % (last["g"], last["h"])

    # ------------------------------------------------------------------ chain
    def _chain(self):
        if not self.path.exists():
            return []
        chain, prev = [], "0" * 64
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
            for line in lines:
                entry = json.loads(line)
                if (set(entry) - {"sig"}) != {"g", "d", "p", "h"} or entry["p"] != prev or not _HEX.fullmatch(entry["d"]):
                    raise ValueError("broken link")
                if entry["h"] != _receipt_hash(entry["g"], entry["d"], entry["p"]) or type(entry["g"]) is not int:
                    raise ValueError("bad receipt")
                if chain and entry["g"] != chain[-1]["g"] + 1:
                    raise ValueError("generation gap")
                chain.append(entry)
                prev = entry["h"]
        except Exception:
            raise PermissionError("witness chain damaged")
        return chain

    def record(self, generation, digest, reason="publish", by=""):
        if type(generation) is not int or generation < 1 or not isinstance(digest, str) or not _HEX.fullmatch(digest):
            raise ValueError("record")
        with IdentityLock(self.guard, timeout=3, label="bridge-witness"):
            chain = self._chain()
            if chain and generation == chain[-1]["g"] and digest == chain[-1]["d"]:
                return                                            # idempotent retry
            if (chain and generation != chain[-1]["g"] + 1) or (not chain and generation != 1):
                raise PermissionError("generation must follow the chain")
            prev = chain[-1]["h"] if chain else "0" * 64
            entry = {"g": generation, "d": digest, "p": prev, "h": _receipt_hash(generation, digest, prev)}
            if self.signer is not None:
                entry["sig"] = self.signer(entry["h"].encode("ascii")).hex()
            with self.path.open("ab") as handle:
                handle.write((json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())

    def latest(self):
        chain = self._chain()
        if self.pin is not None:
            generation, receipt = self.pin
            if not chain or chain[-1]["g"] < generation:
                raise PermissionError("witness older than the owner-held pin (rollback)")
            at_pin = next((e for e in chain if e["g"] == generation), None)
            if at_pin is None or at_pin["h"] != receipt:
                raise PermissionError("witness diverges from the owner-held pin")
        return (chain[-1]["g"], chain[-1]["d"]) if chain else None
