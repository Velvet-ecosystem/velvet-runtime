import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from integrity import Bundle, Component, Verifier, signing_input, approval_input
from recovery import Recovery, Image, config_input
from emergency_demo import local_panel


def public(k):
    return k.public_key().public_bytes_raw()


def healthy(image):
    return image.bundle.payload.startswith(b"fixture-") and image.config.startswith(b"setting-")


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.db"
        self.dev, self.owner, self.repair = [Ed25519PrivateKey.generate() for _ in range(3)]
        self.key = os.urandom(32)
        self.parts = (Component("codec", "1", b"inert"),)
        self.args = self.path, "site", "bench", public(self.owner), public(self.repair)
        self.d = Recovery.create(*self.args, "audio", public(self.dev), self.parts, self.key)
        self.old, self.new = self.image(7), self.image(8)
        self.d.activate(self.d.stage(self.old), healthy)

    def reopen(self, key=None):
        return Recovery(Verifier(*self.args, {"audio":(public(self.dev), self.parts)}),
                        self.parts, key or self.key)

    def signatures(self, b, purpose="repair"):
        key = self.dev if purpose == "update" else self.repair
        msg = signing_input(b, purpose)
        sig = key.sign(msg)
        return sig, self.owner.sign(approval_input("site", msg, public(key), sig))

    def image(self, n, config=None):
        b = Bundle("audio", "bench", n, ("fixture-%d" % n).encode(), self.parts)
        c = config or ("setting-private-%d" % n).encode()
        return Image(b, c, *self.signatures(b, "update"),
                     self.owner.sign(config_input("site", b, c)))

    def sql(self, command, args=()):
        with sqlite3.connect(self.path) as db:
            return db.execute(command, args).fetchall()

    def damage(self):
        self.sql("UPDATE slots SET payload=X'00' WHERE role='active'")

    def crash(self, point, operation):
        pid = os.fork()
        if pid == 0:
            try:
                operation(lambda here: os._exit(77) if here == point else None)
            finally:
                os._exit(78)
        self.assertEqual(os.waitpid(pid, 0)[1], 77 << 8)

    def test_staged_invisible(self):
        self.d.stage(self.new)
        self.assertEqual(self.reopen().boot(), self.old)

    def test_bad_health(self):
        state = self.d.stage(self.new)
        with self.assertRaises(ValueError):
            self.d.activate(state, lambda image: False)
        self.assertEqual(self.d.boot(), self.old)
        self.d.activate(state, healthy)
        self.assertEqual(self.d.boot(), self.new)

    def test_wrong_candidate(self):
        state = self.d.stage(self.new)
        self.d.stage(self.image(9))
        with self.assertRaises(ValueError):
            self.d.activate(state, healthy)
        self.assertEqual(self.d.boot(), self.old)

    def test_staged_damage(self):
        state = self.d.stage(self.new)
        self.sql("UPDATE slots SET payload=X'01' WHERE role='stage'")
        with self.assertRaises((InvalidSignature, InvalidTag)):
            self.d.activate(state, healthy)
        self.assertEqual(self.d.boot(), self.old)

    def test_tampered_config(self):
        with self.assertRaises(InvalidSignature):
            self.d.stage(self.new._replace(config=b"changed"))

    def test_cross_release_approval(self):
        with self.assertRaises(InvalidSignature):
            self.d.stage(self.new._replace(config_approval=self.old.config_approval))

    def test_wrong_key(self):
        with self.assertRaises(InvalidTag):
            self.reopen(os.urandom(32)).boot()

    def test_no_plain_settings_in_db(self):
        self.d.stage(self.new)
        data = self.path.read_bytes()
        for item in (self.old, self.new):
            self.assertNotIn(item.config, data)

    def test_settings_swap(self):
        self.d.stage(self.new)
        self.sql("UPDATE slots SET sealed=(SELECT sealed FROM slots WHERE role='stage') WHERE role='active'")
        with self.assertRaises(InvalidTag):
            self.reopen().boot()

    def test_authorized_restore(self):
        self.damage()
        with self.assertRaises(InvalidTag):
            self.d.boot()
        self.d.restore(*self.signatures(self.old.bundle))
        self.assertEqual(self.reopen().boot(), self.old)

    def test_wrong_repair_approval(self):
        self.damage()
        sig, consent = self.signatures(self.old.bundle)
        for pair in ((sig, bytes(64)), (bytes(64), consent)):
            with self.assertRaises(InvalidSignature):
                self.d.restore(*pair)
        with self.assertRaises(InvalidTag):
            self.d.boot()

    def test_broken_backup(self):
        self.sql("UPDATE slots SET sealed=zeroblob(64) WHERE role='backup'")
        with self.assertRaises(InvalidTag):
            self.d.restore(*self.signatures(self.old.bundle))
        self.assertEqual(self.d.boot(), self.old)

    def test_no_previous_release_recovery(self):
        self.d.activate(self.d.stage(self.new), healthy)
        with self.assertRaises(InvalidSignature):
            self.d.restore(*self.signatures(self.old.bundle))
        self.d.restore(*self.signatures(self.new.bundle))
        with self.assertRaises(ValueError):
            self.reopen().stage(self.old)

    def test_alternate_signed_config_rejected(self):
        alt = self.image(8, b"setting-alternate")
        self.d.stage(alt)
        row = self.sql("SELECT sealed,approval FROM slots WHERE role='stage'")[0]
        self.d.activate(self.d.stage(self.new), healthy)
        self.sql("UPDATE slots SET sealed=?,approval=? WHERE role='backup'", row)
        with self.assertRaises(ValueError):
            self.d.restore(*self.signatures(self.new.bundle))

    def test_inconsistent_history(self):
        self.sql("DELETE FROM settings")
        with self.assertRaises(ValueError):
            self.d.boot()

    def test_loss_and_manual_fixture(self):
        self.path.unlink()
        with self.assertRaises(sqlite3.Error):
            self.d.boot()
        self.assertFalse(self.path.exists())
        self.assertIn("Manual help", local_panel())

    def test_damaged_active_blocks_updates(self):
        self.damage()
        with self.assertRaises(InvalidTag):
            self.d.stage(self.new)

    def test_stage_interruptions(self):
        for point in ("stage-write", "stage-commit"):
            self.crash(point, lambda hook: self.d.stage(self.new, hook))
            self.assertEqual(self.reopen().boot(), self.old)
            self.assertEqual(len(self.sql("SELECT seq FROM slots WHERE role='stage'")),
                             int(point == "stage-commit"))

    def test_activation_interruptions(self):
        state = self.d.stage(self.new)
        for point in ("health", "active-write", "backup-write", "before-commit", "after-commit"):
            self.crash(point, lambda hook: self.d.activate(state, healthy, hook))
            expected = self.new if point == "after-commit" else self.old
            self.assertEqual(self.reopen().boot(), expected)
            self.assertEqual(self.sql("SELECT seq FROM slots WHERE role='backup'"), [(expected.bundle.sequence,)])
        with self.assertRaises(ValueError):
            self.reopen().stage(self.old)

    def test_repair_interruptions(self):
        self.damage()
        pair = self.signatures(self.old.bundle)
        self.crash("repair-write", lambda hook: self.d.restore(*pair, hook))
        with self.assertRaises(InvalidTag):
            self.reopen().boot()
        self.crash("repair-commit", lambda hook: self.d.restore(*pair, hook))
        self.assertEqual(self.reopen().boot(), self.old)

    def test_external_both_slots_lost(self):
        self.sql("DELETE FROM slots")
        self.d.restore_offline(self.old, *self.signatures(self.old.bundle))
        self.assertEqual(self.reopen().boot(), self.old)
        self.damage()
        self.d.restore(*self.signatures(self.old.bundle))
        self.assertEqual(self.d.boot(), self.old)

    def test_external_no_history(self):
        self.sql("DELETE FROM releases")
        with self.assertRaises(ValueError):
            self.d.restore_offline(self.old, *self.signatures(self.old.bundle))

    def test_external_rejects_downgrade(self):
        self.d.activate(self.d.stage(self.new), healthy)
        with self.assertRaises(ValueError):
            self.d.restore_offline(self.old, *self.signatures(self.old.bundle))
        self.assertEqual(self.d.boot(), self.new)

    def test_external_interruptions(self):
        self.sql("DELETE FROM slots")
        pair = self.signatures(self.old.bundle)
        self.crash("external-backup", lambda hook: self.d.restore_offline(self.old, *pair, hook))
        self.assertEqual(self.sql("SELECT role FROM slots"), [])
        self.crash("external-commit", lambda hook: self.d.restore_offline(self.old, *pair, hook))
        self.assertEqual(self.reopen().boot(), self.old)
