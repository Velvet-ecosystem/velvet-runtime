"""Local build-time choice. No algorithm selection from peers or stored data."""
from hashlib import sha256

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.mldsa import (
    MLDSA65PrivateKey, MLDSA65PublicKey,
)

SUITE = b"velvet/sentinel/cr1/ml-dsa-65"
PUBLIC_SIZE = 1952
SIGNATURE_SIZE = 3309


def generate_test_key():
    """Ephemeral fixtures only. Verification never needs private material."""
    return MLDSA65PrivateKey.generate()


def _parse(raw):
    if type(raw) is not bytes or len(raw) != PUBLIC_SIZE:
        raise ValueError("expected raw ML-DSA-65 public key")
    return MLDSA65PublicKey.from_public_bytes(raw)


def fingerprint(key):
    _parse(key)
    return sha256(SUITE + b"\0" + key).hexdigest()


def verify(key, sig, message):
    if type(sig) is not bytes or len(sig) != SIGNATURE_SIZE:
        raise InvalidSignature()
    _parse(key).verify(sig, message)
