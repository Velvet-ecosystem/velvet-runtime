import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from containment import ProtectedRegistry, LocalLane
from devices import Registry, enrollment, revocation
from isolation import Isolation, Zone
from review import approval, Input, Result
from watch import Signal
from emergency_demo import local_panel


def pub(key):
    return key.public_key().public_bytes_raw()


class ContainmentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "demo.db"
        self.owner, self.signer = (Ed25519PrivateKey.generate() for _ in range(2))
        self.args = (self.path, "founder", pub(self.owner))
        self.r = ProtectedRegistry.provision(*self.args)
        self.keys = {}
        for p in ("phone", "audio"):
            self.add(p)
        self.r.initialize()
        self.t = 0
        self.net = Isolation(self.r, {"phone": Zone.MOBILE, "audio": Zone.HIVE})
        self.lane = self.open_lane()
        self.data = dict(action="text", contact="alpha", body="Private demo")

    def add(self, p):
        k = self.keys[p] = Ed25519PrivateKey.generate()
        msg = enrollment("founder", p, pub(k), "observe")
        self.r.enroll(p, pub(k), "observe", self.owner.sign(msg), k.sign(b"device-proof/" + msg))

    def open_lane(self):
        return LocalLane(self.r, "phone", pub(self.signer), lambda: self.t)

    def hold(self):
        p = self.lane.propose(Input.TAP, "owner", self.data)
        ch = self.lane.reviewed(p, "owner")
        args = Input.TAP, p, "owner", self.signer.sign(approval(p, Input.TAP, ch))
        self.lane.submit(*args)
        return args

    def admin(self, action="isolate", p="phone"):
        r = ProtectedRegistry(*self.args)
        sig = self.owner.sign(r.command(p, action))
        r.apply(p, action, sig)
        return sig

    def start(self, p="phone"):
        z = Zone.MOBILE if p == "phone" else Zone.HIVE
        return self.net.begin(p, z, "session", "demo", "founder", "runtime-status")

    def test_process_restart(self):
        self.admin()
        subprocess.run([sys.executable, "-B", "-c", """
from containment import ProtectedRegistry
import sys
r = ProtectedRegistry(sys.argv[1], 'founder', bytes.fromhex(sys.argv[2]))
if r.challenge('phone','s','i') or not r.challenge('audio','s','i'):
    sys.exit(1)
""", str(self.path), pub(self.owner).hex()], check=True)

    def test_pending_network_blocked(self):
        n, m = self.start()
        self.admin()
        self.assertIsNone(self.net.finish("phone", Zone.MOBILE, "session", n, self.keys["phone"].sign(m)))

    def test_old_challenge_after_recovery(self):
        n, m = self.start()
        self.admin()
        self.admin("recover")
        self.assertIsNone(self.net.finish("phone", Zone.MOBILE, "session", n, self.keys["phone"].sign(m)))
        self.assertIsNotNone(self.start())

    def test_stale_recovery(self):
        self.admin()
        old = self.admin("recover")
        self.admin()
        with self.assertRaises(InvalidSignature):
            self.r.apply("phone", "recover", old)
        self.assertIsNone(self.start())

    def test_stale_quarantine(self):
        old = self.admin()
        self.admin("recover")
        with self.assertRaises(InvalidSignature):
            self.r.apply("phone", "isolate", old)
        self.assertIsNotNone(self.start())

    def test_different_target(self):
        sig = self.owner.sign(self.r.command("phone", "isolate"))
        with self.assertRaises(InvalidSignature):
            self.r.apply("audio", "isolate", sig)
        self.assertIsNotNone(self.start("audio"))

    def test_peer_cannot_accuse(self):
        sig = self.keys["audio"].sign(self.r.command("phone", "isolate"))
        with self.assertRaises(InvalidSignature):
            self.r.apply("phone", "isolate", sig)
        self.assertIsNotNone(self.start())

    def test_false_report(self):
        with self.assertRaises(TypeError):
            self.lane.local_signal({"peer": "audio", "reason": "privilege"})
        self.assertIsNotNone(self.start("audio"))
        self.assertIsNotNone(self.start())

    def test_peer_cannot_release_itself(self):
        self.admin()
        sig = self.keys["phone"].sign(self.r.command("phone", "recover"))
        with self.assertRaises(InvalidSignature):
            self.r.apply("phone", "recover", sig)
        self.assertIsNone(self.start())

    def test_simultaneous_recovery(self):
        self.admin()
        sig = self.owner.sign(self.r.command("phone", "recover"))
        def attempt(_):
            try:
                self.r.apply("phone", "recover", sig)
                return 1
            except ValueError:
                return 0
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(4))), 1)

    def test_revocation_overrides_recovery(self):
        self.admin()
        sig = self.owner.sign(self.r.command("phone", "recover"))
        self.r.revoke("phone", self.owner.sign(revocation("founder", "phone")))
        with self.assertRaises(ValueError):
            self.r.apply("phone", "recover", sig)
        self.assertIsNone(self.start())

    def test_duplicate_persists(self):
        args = self.hold()
        self.lane.submit(*args)
        self.assertTrue(self.lane.stopped)
        self.t = 1
        self.assertIsNone(self.lane.release(args[1], "owner"))
        with self.assertRaises(ValueError):
            self.open_lane()
        self.assertIsNone(self.start())
        self.assertIsNotNone(self.start("audio"))

    def test_held_action_never_revives(self):
        args = self.hold()
        self.admin()
        self.admin("recover")
        self.t = 1
        self.assertIsNone(self.lane.release(args[1], "owner"))
        self.lane = self.open_lane()
        self.assertIsNone(self.lane.release(args[1], "owner"))
        fresh = self.hold()
        self.t = 2
        self.assertIs(self.lane.release(fresh[1], "owner"), Result.TEXT)

    def test_unrelated_action_survives(self):
        p = self.hold()[1]
        self.admin(p="audio")
        self.t = 1
        self.assertIs(self.lane.release(p, "owner"), Result.TEXT)
        self.assertIsNone(self.start("audio"))

    def test_threshold(self):
        for _ in range(2):
            self.lane.local_signal(Signal.DENIAL)
        self.assertFalse(self.lane.stopped)
        self.lane.local_signal(Signal.DENIAL)
        self.assertIsNone(self.start())

    def test_no_legacy_admission(self):
        self.assertIsNone(Registry(*self.args).challenge("audio", "session", "demo"))

    def test_no_reset(self):
        self.admin()
        with self.assertRaises(ValueError):
            self.r.initialize()
        self.assertIsNone(self.start())

    def test_missing_row(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM containment WHERE peer='phone'")
        self.assertIsNone(self.start())
        self.assertIsNotNone(self.start("audio"))

    def test_missing_db_and_emergency_menu(self):
        p = self.hold()[1]
        self.path.unlink()
        self.t = 1
        self.assertIsNone(self.lane.release(p, "owner"))
        self.assertTrue(self.lane.stopped)
        self.assertFalse(self.path.exists())
        self.assertIn("Manual help", local_panel())

    def test_separate_signer(self):
        for key in (self.owner, self.keys["phone"]):
            with self.assertRaises(ValueError):
                LocalLane(self.r, "phone", pub(key))

    def test_no_message_in_quarantine_table(self):
        args = self.hold()
        self.lane.submit(*args)
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT * FROM containment").fetchall()
        self.assertNotIn(self.data["body"], repr(rows))
        self.assertIn("duplicate", repr(rows))

    def test_sixteen_valid_submissions(self):
        p = self.lane.propose(Input.TAP, "owner", self.data)
        ch = self.lane.reviewed(p, "owner")
        sig = self.signer.sign(approval(p, Input.TAP, ch))
        with ThreadPoolExecutor(16) as pool:
            results = list(pool.map(lambda _: self.lane.submit(Input.TAP, p, "owner", sig), range(16)))
        self.assertEqual(results, [None]*16)
        self.t = 1
        self.assertIsNone(self.lane.release(p, "owner"))
        self.assertIsNone(ProtectedRegistry(*self.args).challenge("phone", "s", "i"))
        self.assertIsNotNone(self.start("audio"))
        self.assertIn("Manual help", local_panel())

    def test_no_access_for_late_enrollment(self):
        self.add("extra")
        self.assertIsNone(self.r.challenge("extra", "s", "i"))

    def test_corruption_blocks_release(self):
        p = self.hold()[1]
        self.path.write_bytes(b"broken fixture")
        self.t = 1
        self.assertIsNone(self.lane.release(p, "owner"))
        self.assertTrue(self.lane.stopped)
