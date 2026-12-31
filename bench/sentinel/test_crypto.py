"""No transport, persisted secrets or negotiated fallback."""
from pathlib import Path
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey
from devices import Registry
from signature_provider import fingerprint, generate_test_key, verify


class Crypto(unittest.TestCase):
    def setUp(self):
        self.key = generate_test_key()
        self.pub = self.key.public_key().public_bytes_raw()
        self.msg = b"bench"
        self.sig = self.key.sign(self.msg)

    def test_round_trip(self):
        self.assertEqual((len(self.pub), len(self.sig)), (1952, 3309))
        verify(self.pub, self.sig, self.msg)

    def test_legacy_sizes(self):
        with self.assertRaises(ValueError):
            fingerprint(bytes(32))
        with self.assertRaises(InvalidSignature):
            verify(self.pub, bytes(64), self.msg)

    def test_wrong_message(self):
        with self.assertRaises(InvalidSignature):
            verify(self.pub, self.sig, self.msg + b"!")

    def test_reject_malformed(self):
        for raw in (self.pub[:-1], self.pub + b"x", bytearray(self.pub)):
            with self.assertRaises(ValueError):
                fingerprint(raw)
        for sig in (self.sig[:-1], self.sig + b"x", bytearray(self.sig)):
            with self.assertRaises(InvalidSignature):
                verify(self.pub, sig, self.msg)

    def test_owner_change_requires_fresh_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            Registry.provision(path, "bench", self.pub)
            new = generate_test_key().public_key().public_bytes_raw()
            with self.assertRaises(ValueError):
                Registry(path, "bench", new)
            with self.assertRaises(FileExistsError):
                Registry.provision(path, "bench", new)
            Registry(path, "bench", self.pub)

    def test_kem_library_round_trip(self):
        key = MLKEM768PrivateKey.generate()
        shared, ciphertext = key.public_key().encapsulate()
        self.assertEqual((len(shared), len(ciphertext)), (32, 1088))
        self.assertTrue(key.decapsulate(ciphertext) == shared)
