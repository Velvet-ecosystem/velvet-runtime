import unittest

from cryptography.exceptions import InvalidSignature
from containment import ProtectedRegistry
from cr6 import StatusRegistry
from devices import Registry, encode, fingerprint
from integrity import Verifier, approval_input, canonical, digest, manifest, PROFILE
from recovery import Checkpoint, Recovery
from test_regression import fixture
import test_cr6 as clients
import test_integrity as packages
import test_recovery as images


class Downgrade(unittest.TestCase):
    def test_status_store_rejects_old_dispatchers(self):
        with fixture(clients.CrossSurface) as c:
            for cls in (Registry, ProtectedRegistry):
                with self.assertRaises(ValueError):
                    cls(*c.args)
            self.assertIsNotNone(c.finish(c.reply(c.start())))

    def test_generic_store_requires_explicit_reprovision(self):
        with fixture(clients.CrossSurface) as c:
            args = c.args[0].with_name("old.db"), *c.args[1:]
            ProtectedRegistry.provision(*args).initialize()
            with self.assertRaises(ValueError):
                StatusRegistry(*args)

    def test_old_proof_same_key_and_nonce(self):
        with fixture(clients.CrossSurface) as c:
            request = c.start()
            nonce = request[5:69]
            key = c.keys["ios"]
            legacy = encode("observe", "bench", "ios",
                            fingerprint(key.public_key().public_bytes_raw()),
                            "session", "status", "runtime-status", nonce.decode())
            self.assertIsNone(c.finish(b"VCR6R"+nonce+key.sign(legacy)))
            self.assertIsNone(c.finish(c.reply(request)))

    def test_old_manifest_profile(self):
        with fixture(packages.SoftwareBench) as b:
            legacy = manifest(b.b).replace(b'"'+PROFILE.encode()+b'",', b"", 1)
            self.assertNotEqual(legacy, manifest(b.b))
            msg = canonical("update", digest(legacy))
            sig = b.dev.sign(msg)
            consent = b.owner.sign(approval_input("site", msg, packages.raw(b.dev), sig))
            with self.assertRaises(InvalidSignature):
                b.v.check(b.b, "update", sig, consent)
            self.assertEqual(b.v.check(*b.package()).sequence, 7)

    def test_substituted_developer(self):
        with fixture(packages.SoftwareBench) as b:
            policy = {"audio": (packages.raw(b.other), (b.lib,))}
            reopened = Verifier(*b.args[:-1], policy)
            with self.assertRaises(ValueError):
                reopened.check(*b.package(signer=b.other))

    def test_substituted_dependency(self):
        with fixture(packages.SoftwareBench) as b:
            parts = (b.lib._replace(version="0.1"),)
            reopened = Verifier(*b.args[:-1], {"audio": (packages.raw(b.dev), parts)})
            with self.assertRaises(ValueError):
                reopened.check(*b.package(b.b._replace(dependencies=parts)))

    def test_fresh_install_floor(self):
        with fixture(packages.SoftwareBench) as b:
            args = b.path.with_name("new.db"), *b.args[1:]
            floors = {"audio": 8, "vision": 3}
            store = Verifier.provision(*args, minimums=floors)
            floors["audio"] = 1
            for v in (store, Verifier(*args), Verifier(*args, minimums=floors)):
                with self.assertRaises(ValueError):
                    v.check(*b.package())
            self.assertEqual(store.check(*b.package(b.b._replace(sequence=8))).sequence, 8)

    def test_invalid_floor(self):
        with fixture(packages.SoftwareBench) as b:
            for floors in ({}, {"audio": 1}, {"audio": True, "vision": 1},
                           {"audio": 0, "vision": 1}, {"audio": 2**63, "vision": 1}):
                with self.assertRaises(ValueError):
                    Verifier(*b.args, minimums=floors)

    def test_staged_candidate_cannot_regress(self):
        with fixture(images.RecoveryTests) as b:
            staged = b.d.stage(b.image(9))
            with self.assertRaises(ValueError):
                b.reopen().stage(b.new)
            b.reopen().activate(staged, images.healthy)
            self.assertEqual(b.reopen().boot().bundle.sequence, 9)


class ExternalHistory(unittest.TestCase):
    def setUp(self):
        b = images.RecoveryTests()
        self.addCleanup(b.doCleanups)
        b.setUp()
        self.b = b
        self.path = b.path.with_name("guarded.db")
        self.args = self.path, *b.args[1:]
        self.policy = {"audio": (images.public(b.dev), b.parts)}
        self.guard = Recovery.create(*self.args, "audio", images.public(b.dev),
                                     b.parts, b.key, minimum=7, checkpoint_reader=self.read)
        self.floor = Checkpoint(self.guard.installation, 0, "", "")
        self.guard.activate(self.guard.stage(b.old), images.healthy)
        self.floor = self.guard.checkpoint()

    def read(self, installation):
        return self.floor

    def reopen(self, guarded=True):
        v = Verifier(*self.args, self.policy, minimums={"audio": 7})
        return Recovery(v, self.b.parts, self.b.key, checkpoint_reader=self.read if guarded else None)

    def test_whole_database_rollback(self):
        snapshot = self.path.read_bytes()
        self.guard.activate(self.guard.stage(self.b.new), images.healthy)
        self.floor = self.guard.checkpoint()
        self.path.write_bytes(snapshot)
        old = self.reopen()
        sig = self.b.signatures(self.b.old.bundle)
        for op in (old.boot, old.checkpoint, lambda: old.stage(self.b.new),
                   lambda: old.restore(*sig), lambda: old.restore_offline(self.b.old, *sig)):
            with self.assertRaises(ValueError):
                op()

    def test_guard_cannot_be_omitted(self):
        with self.assertRaises(ValueError):
            self.reopen(False).boot()

    def test_bad_external_records(self):
        good = self.floor
        for bad in (None, good._replace(sequence=True), good._replace(installation="elsewhere"),
                    good._replace(manifest_sha256="a"*64), good._replace(config_sha256="b"*64)):
            self.floor = bad
            with self.assertRaises(ValueError):
                self.reopen().boot()

    def test_current_repair_permitted(self):
        b = self.b
        self.guard.restore_offline(b.old, *b.signatures(b.old.bundle))
        self.assertEqual(self.reopen().boot(), b.old)
        self.assertEqual(self.reopen().checkpoint(), self.floor)

    def test_no_direct_history_update(self):
        b = self.b
        with self.assertRaises(ValueError):
            self.guard.v.check(b.new.bundle, "update", b.new.signature, b.new.consent)
        self.assertEqual(self.reopen().boot(), b.old)
