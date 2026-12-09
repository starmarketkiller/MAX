"""Offline signer for synthetic fixtures. Jarvis verification does not import this module."""
from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from .signed_attestation import canonical


def generate_keypair() -> tuple[Ed25519PrivateKey, bytes]:
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private, public


def sign_payload(private: Ed25519PrivateKey, payload: dict) -> bytes:
    signature = private.sign(canonical(payload))
    envelope = {"algorithm": "Ed25519", "payload": payload, "signature": signature.hex()}
    return canonical(envelope)


def private_bytes(private: Ed25519PrivateKey) -> bytes:
    """Present so tests can prove a verifier was not given this material. Do not persist it."""
    return private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
