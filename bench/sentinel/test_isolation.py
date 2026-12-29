import concurrent.futures
import tempfile
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from devices import Registry, enrollment, revocation
from isolation import Isolation, Zone
from emergency_demo import local_panel
from sentinel import screen, Source


def raw(k):
    return k.public_key().public_bytes_raw()


class NetworkBench(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.owner = Ed25519PrivateKey.generate()
        self.path = Path(folder.name) / "test.db"
        self.args = self.path, "founder", raw(self.owner)
        self.r = Registry.provision(*self.args)
        self.now = 0
        self.r.clock = lambda: self.now
        self.z = {"audio": Zone.HIVE, "phone": Zone.MOBILE, "home": Zone.HOME}
        self.keys = {}
        for peer in self.z:
            self.add(peer)
        self.g = Isolation(self.r, self.z)

    def add(self, peer):
        key = self.keys[peer] = Ed25519PrivateKey.generate()
        m = enrollment("founder", peer, raw(key), "observe")
        self.r.enroll(peer, raw(key), "observe", self.owner.sign(m),
                      key.sign(b"device-proof/" + m))

    def start(self, peer="audio", target="founder", route="runtime-status"):
        return self.g.begin(peer, self.z[peer], "link", "check", target, route)

    def finish(self, ticket, peer="audio"):
        n, m = ticket
        return self.g.finish(peer, self.z[peer], "link", n, self.keys[peer].sign(m))

    def isolate(self):
        self.g.isolate("audio", self.owner.sign(revocation("founder", "audio")))

    def test_evidence_only(self):
        for p in self.z:
            e = self.finish(self.start(p), p)
            self.assertEqual((e.peer, e.remote, e.physical_presence), (p, True, False))
            self.assertIsNone(screen(Source.HIVE, dict(intent_id=e.intent, route_id=e.route)))

    def test_no_lateral_or_protected_destinations(self):
        self.extend()
        for p in self.z:
            for target in (*self.z, "vault", "can", "emergency", "internet", "admin", None):
                self.assertIsNone(self.start(p, target))
        self.assertFalse(self.r.pending)

    def test_no_protected_routes(self):
        for route in ("call", "emergency", "relay", "can-write", "shell",
                      "runtime-status ", "vault-read", "pair", None, {}):
            self.assertIsNone(self.start(route=route))

    def test_ingress_binding(self):
        for z in (Zone.MOBILE, "hive", None):
            self.assertIsNone(self.g.begin("audio", z, "link", "check", "founder", "runtime-status"))

    def test_enrolled_but_unlisted(self):
        self.add("spare")
        self.assertIsNone(self.g.begin("spare", Zone.HIVE, "link", "check", "founder", "runtime-status"))

    def test_listed_but_unknown(self):
        self.z["spare"] = Zone.HIVE
        self.g = Isolation(self.r, self.z)
        self.assertIsNone(self.start("spare"))

    def test_session_and_zone_swaps_do_not_consume(self):
        t = self.start()
        n, m = t
        for zone, session in ((Zone.HOME, "link"), (Zone.HIVE, "other")):
            self.assertIsNone(self.g.finish("audio", zone, session, n, self.keys["audio"].sign(m)))
        self.assertIsNone(self.finish(t, "phone"))
        self.assertIsNotNone(self.finish(t))

    def test_concurrent_peer_cap(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            starts = list(pool.map(lambda _: self.start(), range(32)))
        self.assertEqual(sum(t is not None for t in starts), 2)
        self.assertIsNotNone(self.start("phone"))

    def extend(self):
        for i in range(9):
            p = "node-" + str(i)
            self.add(p)
            self.z[p] = Zone.HIVE
        self.g = Isolation(self.r, self.z)

    def test_global_capacity_and_expiry(self):
        self.extend()
        for p in list(self.z)[:8]:
            for _ in range(2):
                self.assertIsNotNone(self.start(p))
        self.assertIsNone(self.start("node-8"))
        self.now = 30
        self.assertIsNotNone(self.start("node-8"))
        self.assertEqual(len(self.r.pending), 1)

    def test_global_burst(self):
        self.extend()
        for p in list(self.z)[:8]:
            for _ in range(4):
                self.assertIsNotNone(self.finish(self.start(p), p))
        self.assertIsNone(self.start("node-8"))
        self.now = 10
        self.assertIsNotNone(self.start("node-8"))

    def test_bad_proof_budget(self):
        for _ in range(4):
            n, m = self.start()
            self.assertIsNone(self.g.finish("audio", Zone.HIVE, "link", n, bytes(64)))
        self.assertIsNone(self.start())
        self.assertIsNotNone(self.start("phone"))
        self.now = 10
        self.assertIsNotNone(self.start())

    def test_isolation_cancels_and_survives_reopen(self):
        t = self.start()
        other = self.start("phone")
        self.isolate()
        self.assertNotIn(t[0], self.r.pending)
        self.assertIsNone(self.finish(t))
        self.assertIsNotNone(self.finish(other, "phone"))
        self.g = Isolation(Registry(*self.args), self.z)
        self.assertIsNone(self.start())
        self.assertIsNotNone(self.start("home"))

    def test_unsigned_isolation_fails(self):
        with self.assertRaises(InvalidSignature):
            self.g.isolate("audio", bytes(64))
        self.assertIsNotNone(self.start())

    def test_local_controls_independent_at_capacity(self):
        self.extend()
        for p in list(self.z)[:8]:
            for _ in range(2):
                self.assertIsNotNone(self.start(p))
        self.assertIn("Manual help", local_panel())
        self.assertIsNotNone(screen(Source.LOCAL_UI, dict(intent_id="local", route_id="runtime-status")))

    def test_registry_loss(self):
        t = self.start()
        self.path.unlink()
        self.assertIsNone(self.finish(t))
        self.assertIsNone(self.start("home"))
        self.assertIn("Manual help", local_panel())

    def test_clock_rollback(self):
        self.now = 2
        t = self.start()
        self.now = 1
        self.assertIsNone(self.finish(t))
        self.now = 3
        self.assertIsNone(self.finish(t))

    def test_external_revocation_during_handshake(self):
        t = self.start()
        Registry(*self.args).revoke("audio", self.owner.sign(revocation("founder", "audio")))
        self.assertIsNone(self.finish(t))

    def test_parallel_replay(self):
        t = self.start()
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: self.finish(t), range(16)))
        self.assertEqual(sum(r is not None for r in results), 1)
