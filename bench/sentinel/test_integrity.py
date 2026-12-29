from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from integrity import (Bundle, Component, Verifier, approval_input, inventory, manifest,
                       signing_input, digest)


def raw(key):
    return key.public_key().public_bytes_raw()


class SoftwareBench(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "history.db"
        self.dev, self.owner, self.recovery, self.other = (Ed25519PrivateKey.generate() for _ in range(4))
        self.lib = Component("codec", "1.0", b"demo library")
        self.b = Bundle("audio", "bench", 7, b"inert release", (self.lib,))
        self.policy = {"audio": (raw(self.dev), (self.lib,)), "vision": (raw(self.other), ())}
        self.args = (self.path, "site", "bench", raw(self.owner), raw(self.recovery), self.policy)
        self.v = Verifier.provision(*self.args)

    def package(self, b=None, purpose="update", signer=None, owner=None, site="site"):
        b = self.b if b is None else b
        signer = signer or (self.dev if purpose == "update" else self.recovery)
        msg = signing_input(b, purpose)
        sig = signer.sign(msg)
        consent = (owner or self.owner).sign(approval_input(site, msg, raw(signer), sig))
        return b, purpose, sig, consent

    def deny(self, args):
        with self.assertRaises((InvalidSignature, ValueError, sqlite3.Error)):
            self.v.check(*args)

    def test_signed_release(self):
        r = self.v.check(*self.package())
        self.assertEqual(r.manifest_sha256, digest(manifest(self.b)))
        self.assertEqual(inventory(self.b.dependencies)[0][:3], ("codec", "1.0", 12))

    def test_mutation(self):
        self.deny((self.b._replace(payload=b"changed"), *self.package()[1:]))

    def test_changed_sequence(self):
        self.deny((self.b._replace(sequence=8), *self.package()[1:]))

    def test_different_module(self):
        self.deny(self.package(self.b._replace(module="vision", dependencies=())))

    def test_unlisted(self):
        self.deny(self.package(self.b._replace(module="unknown")))

    def test_target(self):
        self.deny(self.package(self.b._replace(target="other")))

    def test_other_site(self):
        self.deny(self.package(site="other"))

    def test_wrong_owner(self):
        self.deny(self.package(owner=self.dev))

    def test_unknown_developer(self):
        self.deny(self.package(signer=self.other))

    def test_owner_consent_not_transferable(self):
        old = self.package()
        self.deny((*self.package(self.b._replace(sequence=8))[:3], old[3]))

    def test_malformed_signatures(self):
        self.deny((*self.package()[:2], None, bytes(64)))
        self.deny((*self.package()[:3], b""))

    def test_dependency_tamper_even_if_signed(self):
        for deps in ((), (self.lib._replace(version="2"),), (self.lib._replace(data=b"other"),),
                     (self.lib, Component("extra", "1", b"x"))):
            self.deny(self.package(self.b._replace(dependencies=deps)))

    def test_duplicate_and_self(self):
        for deps in ((self.lib, self.lib), (self.lib._replace(name="audio"),)):
            with self.assertRaises(ValueError):
                manifest(self.b._replace(dependencies=deps))

    def test_types_and_limits(self):
        for change in (dict(sequence=True), dict(sequence=0), dict(sequence=2**63),
                       dict(payload=b""), dict(payload=bytearray(b"x")), dict(module="../audio"),
                       dict(dependencies=(self.lib,)*33), dict(payload=b"x"*(8*1024*1024+1))):
            with self.assertRaises(ValueError):
                manifest(self.b._replace(**change))

    def test_rejected_does_not_advance(self):
        self.deny(self.package(self.b._replace(sequence=99), owner=self.other))
        self.assertEqual(self.v.check(*self.package()).sequence, 7)

    def test_duplicate(self):
        self.v.check(*self.package())
        self.deny(self.package())

    def test_older_on_reopen(self):
        self.v.check(*self.package())
        self.v = Verifier(*self.args)
        self.deny(self.package(self.b._replace(sequence=6)))

    def test_separate_modules(self):
        self.v.check(*self.package())
        new = self.b._replace(module="vision", sequence=1, dependencies=())
        self.assertEqual(self.v.check(*self.package(new, signer=self.other)).sequence, 1)

    def test_newer(self):
        self.v.check(*self.package())
        self.assertEqual(self.v.check(*self.package(self.b._replace(sequence=8))).sequence, 8)

    def test_valid_repair(self):
        release = self.v.check(*self.package())
        r = self.v.check(*self.package(purpose="repair"))
        self.assertEqual(release.manifest_sha256, r.manifest_sha256)
        self.deny(self.package(self.b._replace(sequence=6)))

    def test_repair_before_release(self):
        self.deny(self.package(purpose="repair"))

    def test_repair_restrictions(self):
        self.v.check(*self.package())
        for change in (dict(sequence=6), dict(sequence=8), dict(payload=b"replacement")):
            self.deny(self.package(self.b._replace(**change), "repair"))

    def test_stale_repair(self):
        self.v.check(*self.package())
        repair = self.package(purpose="repair")
        self.v.check(*self.package(self.b._replace(sequence=8)))
        self.deny(repair)

    def test_role_separation(self):
        self.deny(self.package(signer=self.recovery))
        self.v.check(*self.package())
        self.deny(self.package(purpose="repair", signer=self.dev))
        self.deny(self.package(purpose="repair", owner=self.other))

    def test_key_reuse(self):
        with self.assertRaises(ValueError):
            Verifier(*self.args[:4], raw(self.owner), self.policy)

    def test_missing_store(self):
        self.path.unlink()
        self.deny(self.package())
        self.assertFalse(self.path.exists())

    def test_missing_history(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM releases WHERE module='audio'")
        self.deny(self.package())

    def test_wrong_anchor(self):
        self.v = Verifier(self.path, "other", *self.args[2:])
        self.deny(self.package(site="other"))

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            Verifier.provision(*self.args)

    def test_concurrent_replays(self):
        pkg = self.package()
        def try_once(_):
            try:
                self.v.check(*pkg)
                return 1
            except ValueError:
                return 0
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(try_once, range(16))), 1)

    def test_concurrent_tampering(self):
        pkg = (self.b._replace(payload=b"altered"), *self.package()[1:])
        def attempt(_):
            try:
                self.v.check(*pkg)
                return 1
            except InvalidSignature:
                return 0
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(16))), 0)
        self.assertEqual(self.v.check(*self.package()).sequence, 7)

    def test_fresh_process(self):
        self.v.check(*self.package())
        old = self.package(self.b._replace(sequence=6))
        subprocess.run([sys.executable, "-B", "-c", """
from integrity import Verifier, Component, Bundle
import sys
owner, recovery, dev, sig, consent = map(bytes.fromhex, sys.argv[2:])
lib = Component('codec', '1.0', b'demo library')
v = Verifier(sys.argv[1], 'site', 'bench', owner, recovery, {'audio':(dev,(lib,))})
try:
    v.check(Bundle('audio','bench',6,b'inert release',(lib,)), 'update', sig, consent)
except ValueError as e:
    if str(e) == 'stale or duplicate release':
        sys.exit(0)
    raise
sys.exit(1)
""", str(self.path), raw(self.owner).hex(), raw(self.recovery).hex(),
                        raw(self.dev).hex(), old[2].hex(), old[3].hex()], check=True)

    def test_corrupt_store(self):
        self.path.write_bytes(b"unreadable")
        self.deny(self.package())
