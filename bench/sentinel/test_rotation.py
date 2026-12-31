import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from containment import ProtectedRegistry, LocalLane
from devices import enrollment, revocation
from rotation import commit, prepare, recovery_pin
from signature_provider import generate_test_key


def pub(key):
    return key.public_key().public_bytes_raw()


class Rollover(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.owner, self.old, self.new, self.backup, self.other = (
            generate_test_key() for _ in range(5))
        self.args = Path(temp.name)/"bench.db", "home", pub(self.owner)
        self.r = ProtectedRegistry.provision(*self.args)
        self.add("phone", self.old)
        self.add("watch", self.other)
        pin = recovery_pin("home", pub(self.owner), pub(self.backup))
        self.r.initialize(recovery_key=pub(self.backup), recovery_consent=self.owner.sign(pin))

    def add(self, peer, key):
        msg = enrollment("home", peer, pub(key), "observe")
        self.r.enroll(peer, pub(key), "observe", self.owner.sign(msg),
                      key.sign(b"device-proof/" + msg))

    def sign(self, key=None, mode="rotate"):
        key = key or self.new
        msg, approval = prepare(self.r, "phone", pub(key), mode)
        witness = self.old if mode == "rotate" else self.backup
        return dict(owner_signature=self.owner.sign(msg),
                    enrollment_signature=self.owner.sign(approval),
                    witness_signature=witness.sign(b"witness/" + msg),
                    replacement_signature=key.sign(b"replacement/" + msg))

    def apply(self, proofs, key=None, mode="rotate"):
        commit(self.r, "phone", pub(key or self.new), mode, **proofs)

    def admin(self, action):
        self.r.apply("phone", action, self.owner.sign(self.r.command("phone", action)))

    def check(self, key):
        r = ProtectedRegistry(*self.args)
        nonce, msg = r.challenge("phone", "session", "status")
        self.assertIsNotNone(r.finish(nonce, "session", key.sign(msg)))

    def test_restart_pending_and_lane(self):
        lane = LocalLane(self.r, "phone", pub(generate_test_key()))
        nonce, msg = self.r.challenge("phone", "session", "status")
        self.apply(self.sign())
        self.assertIsNone(self.r.finish(nonce, "session", self.old.sign(msg)))
        lane.reviewed(None, "session")
        self.assertTrue(lane.stopped)
        self.check(self.new)

    def test_recovery_requires_fresh_release(self):
        with self.assertRaises(ValueError):
            self.sign(mode="recover")
        self.admin("isolate")
        stale = self.owner.sign(self.r.command("phone", "recover"))
        with self.assertRaises(ValueError):
            self.sign()
        proofs = self.sign(mode="recover")
        msg, _ = prepare(self.r, "phone", pub(self.new), "recover")
        with self.assertRaises(InvalidSignature):
            self.apply(dict(proofs, witness_signature=self.old.sign(b"witness/" + msg)), mode="recover")
        self.apply(proofs, mode="recover")
        self.r = ProtectedRegistry(*self.args)
        self.assertIsNone(self.r.challenge("phone", "session", "status"))
        with self.assertRaises(InvalidSignature):
            self.r.apply("phone", "recover", stale)
        self.admin("recover")
        self.check(self.new)

    def test_each_proof_required(self):
        proofs = self.sign()
        for field in proofs:
            with self.subTest(field=field), self.assertRaises(InvalidSignature):
                self.apply(dict(proofs, **{field: self.other.sign(b"wrong")}))
        self.check(self.old)

    def test_revocation_wins(self):
        proofs = self.sign()
        self.r.revoke("phone", self.owner.sign(revocation("home", "phone")))
        self.r = ProtectedRegistry(*self.args)
        with self.assertRaises(ValueError):
            self.apply(proofs)
        with self.assertRaises(ValueError):
            self.sign(mode="recover")
        with self.assertRaises(sqlite3.IntegrityError):
            self.add("phone", self.new)
        self.assertIsNone(self.r.challenge("phone", "session", "status"))

    def test_retired_key_cannot_return(self):
        proofs = self.sign()
        self.apply(proofs)
        self.r = ProtectedRegistry(*self.args)
        for key in (self.owner, self.backup, self.other, self.old, self.new):
            with self.assertRaises(ValueError):
                self.sign(key)
        for key in (self.old, self.backup):
            with self.assertRaises(sqlite3.IntegrityError):
                self.add("alias", key)
        with self.assertRaises(ValueError):
            self.apply(proofs)

    def test_generation_change(self):
        proofs = self.sign()
        self.admin("isolate")
        self.admin("recover")
        with self.assertRaises(InvalidSignature):
            self.apply(proofs)
        self.check(self.old)

    def test_interrupted_write_rolls_back(self):
        proofs = self.sign()
        with patch.object(self.r, "_rotate", side_effect=RuntimeError("interrupted")):
            with self.assertRaises(RuntimeError):
                self.apply(proofs)
        self.check(self.old)
        self.apply(proofs)
        self.check(self.new)

    def test_process_exit_before_commit(self):
        # Linux bench. Exit after both updates, before the context manager commits.
        proofs = self.sign()
        rotate = self.r._rotate

        def exit_before_commit(*args):
            rotate(*args)
            os._exit(72)

        pid = os.fork()
        if pid == 0:
            try:
                self.r._rotate = exit_before_commit
                self.apply(proofs)
            finally:
                os._exit(73)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 72)
        self.check(self.old)
        self.apply(proofs)
        self.check(self.new)

    def test_other_revoked_peer_stays_revoked(self):
        self.r.revoke("watch", self.owner.sign(revocation("home", "watch")))
        self.apply(self.sign())
        self.r = ProtectedRegistry(*self.args)
        self.assertIsNone(self.r.challenge("watch", "session", "status"))
        with self.assertRaises(ValueError):
            self.sign(self.other)

    def test_competing_rotations(self):
        keys = [self.new, generate_test_key()]
        jobs = [(self.sign(k), k) for k in keys]

        def run(pair):
            try:
                self.apply(*pair)
                return pair[1]
            except InvalidSignature:
                return None

        with ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(run, jobs)))
        self.assertEqual(len(winners), 1)
        self.check(winners[0])

    def test_wrong_pin_rolls_back_install(self):
        r = ProtectedRegistry.provision(self.args[0].with_name("second.db"), *self.args[1:])
        with self.assertRaises(InvalidSignature):
            r.initialize(recovery_key=pub(self.backup), recovery_consent=self.old.sign(b"x"))
        r.initialize()
