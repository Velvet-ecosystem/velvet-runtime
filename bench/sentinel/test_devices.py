import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from devices import Registry, enrollment, revocation, fingerprint
from sentinel import screen, Source


def public(k):
    return k.public_key().public_bytes_raw()


class Bench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "bench.db"
        self.owner, self.a, self.b = [Ed25519PrivateKey.generate() for _ in range(3)]
        self.args = self.path, "founder", public(self.owner)
        self.r = Registry.provision(*self.args)
        self.now = 0
        self.r.clock = lambda: self.now
        self.add("phone", self.a)

    def add(self, peer, key, scope="observe", owner=None, proof=None):
        m = enrollment("founder", peer, public(key), scope)
        self.r.enroll(peer, public(key), scope, (owner or self.owner).sign(m),
                      (proof or key).sign(b"device-proof/" + m))

    def ask(self):
        return self.r.challenge("phone", "session-a", "check-1")

    def revoke(self):
        other = Registry(*self.args)
        other.revoke("phone", self.owner.sign(revocation("founder", "phone")))

    def test_authenticated_evidence_only(self):
        n, m = self.ask()
        evidence = self.r.finish(n, "session-a", self.a.sign(m))
        self.assertEqual(evidence, ("phone", fingerprint(public(self.a)), "session-a",
                                    "check-1", "runtime-status", True, False))
        self.assertIsNone(screen(Source.MOBILE, dict(route_id=evidence.route,
                                                     intent_id=evidence.intent)))

    def test_owner_required(self):
        with self.assertRaises(InvalidSignature):
            self.add("node", self.b, owner=self.a)

    def test_device_required(self):
        with self.assertRaises(InvalidSignature):
            self.add("node", self.b, proof=self.a)

    def test_reject_owner_as_device(self):
        with self.assertRaises(ValueError):
            self.add("owner", self.owner)

    def test_unknown(self):
        self.assertIsNone(self.r.challenge("unknown", "session-a", "check-1"))

    def test_different_scopes_identical_request(self):
        self.add("node", self.b, "disabled")
        self.assertIsNotNone(self.ask())
        self.assertIsNone(self.r.challenge("node", "session-a", "check-1"))

    def test_peer_swap(self):
        self.add("node", self.b)
        n, m = self.ask()
        n2, m2 = self.r.challenge("node", "session-a", "check-1")
        self.assertIsNone(self.r.finish(n, "session-a", self.b.sign(m)))
        self.assertEqual(self.r.finish(n2, "session-a", self.b.sign(m2)).peer, "node")

    def test_session_swap(self):
        n, m = self.ask()
        self.assertIsNone(self.r.finish(n, "session-b", self.a.sign(m)))

    def test_route_change(self):
        n, m = self.ask()
        self.assertIsNone(self.r.finish(n, "session-a", self.a.sign(m.replace(b"runtime-status", b"other"))))

    def test_one_use(self):
        n, m = self.ask()
        args = n, "session-a", self.a.sign(m)
        self.assertIsNotNone(self.r.finish(*args))
        self.assertIsNone(self.r.finish(*args))

    def test_timeout(self):
        n, m = self.ask()
        self.now = 30
        self.assertIsNone(self.r.finish(n, "session-a", self.a.sign(m)))

    def test_pending_limit(self):
        for _ in range(64):
            self.assertIsNotNone(self.ask())
        self.assertIsNone(self.ask())
        self.now = 31
        self.assertIsNotNone(self.ask())

    def test_pending_revocation(self):
        n, m = self.ask()
        self.revoke()
        self.assertIsNone(self.r.finish(n, "session-a", self.a.sign(m)))
        self.assertIsNone(self.ask())

    def test_restart_process(self):
        self.add("node", self.b)
        self.revoke()
        subprocess.run([sys.executable, "-B", "-c", """
from devices import Registry
import sys
r = Registry(sys.argv[1], 'founder', bytes.fromhex(sys.argv[2]))
if r.challenge('phone','s','i') or not r.challenge('node','s','i'):
    sys.exit(1)
""", str(self.path), public(self.owner).hex()], check=True)

    def test_no_reenrollment(self):
        self.revoke()
        for name, key in (("phone", self.a), ("phone", self.b), ("alias", self.a)):
            with self.assertRaises(sqlite3.IntegrityError):
                self.add(name, key)

    def test_unsigned_revocation(self):
        with self.assertRaises(InvalidSignature):
            self.r.revoke("phone", self.b.sign(revocation("founder", "phone")))
        self.assertIsNotNone(self.ask())

    def test_wrong_anchor(self):
        with self.assertRaises(ValueError):
            Registry(self.path, "founder", public(self.b))

    def test_missing_registry(self):
        n, m = self.ask()
        self.path.unlink()
        self.assertIsNone(self.r.finish(n, "session-a", self.a.sign(m)))
        self.assertFalse(self.path.exists())

    def test_corrupt_store_and_local_panel(self):
        self.path.write_bytes(b"unreadable fixture")
        self.assertIsNone(self.ask())
        subprocess.run([sys.executable, "-B", "-S", "-c", """
import emergency_demo, sys
if 'devices' in sys.modules or 'Manual help' not in emergency_demo.local_panel():
    sys.exit(1)
"""], check=True)

    def test_no_reset(self):
        with self.assertRaises(FileExistsError):
            Registry.provision(*self.args)
