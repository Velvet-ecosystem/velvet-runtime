import unittest
from concurrent.futures import ThreadPoolExecutor
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from review import approval, Input, Result
from watch import Watch, Signal
from emergency_demo import local_panel
from sentinel import Source


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.t = 0
        self.key = Ed25519PrivateKey.generate()
        self.pub = self.key.public_key().public_bytes_raw()
        self.w = Watch(self.pub, "phone", ("audio",), lambda: self.t)
        self.data = dict(action="text", contact="alpha", body="Private test message")
        self.prepare()

    def prepare(self, channel=Input.VOICE):
        self.p = self.w.propose(channel, "owner", self.data)
        challenge = self.w.reviewed(self.p, "owner")
        self.args = channel, self.p, "owner", self.key.sign(approval(self.p, channel, challenge))

    def release(self, t=1):
        self.t = t
        return self.w.release(self.p, "owner")

    def test_hold_then_once(self):
        self.assertIsNone(self.w.submit(*self.args))
        self.assertIsNone(self.release(.999))
        self.assertIs(self.release(), Result.TEXT)
        self.assertIsNone(self.release())

    def test_sixteen_identical_valid_confirmations(self):
        with ThreadPoolExecutor(16) as pool:
            self.assertEqual(list(pool.map(lambda _: self.w.submit(*self.args), range(16))), [None]*16)
        self.assertIsNone(self.release())
        self.assertEqual(self.w.alerts(), ((0, "duplicate"),))

    def test_no_unauthorized_release(self):
        for _ in range(16):
            self.w.submit(*self.args[:3], bytes(64))
        self.assertIsNone(self.release())
        self.assertEqual(self.w.alerts(), ((0, "denial"),))

    def test_simultaneous_release(self):
        self.w.submit(*self.args)
        self.t = 2
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: self.w.release(self.p, "owner"), range(16)))
        self.assertEqual(results.count(Result.TEXT), 1)

    def test_late_replay(self):
        self.w.submit(*self.args)
        self.assertIs(self.release(), Result.TEXT)
        self.w.submit(*self.args)
        self.assertIsNone(self.release(3))

    def test_privilege_during_hold(self):
        self.w.submit(*self.args)
        self.w.observe("phone", Signal.PRIVILEGE)
        self.assertIsNone(self.release())
        self.assertIsNone(self.w.propose(Input.TAP, "owner", self.data))

    def test_revoked_before_submit(self):
        self.w.observe("phone", Signal.REVOKED)
        self.w.submit(*self.args)
        self.assertIsNone(self.release())

    def test_zone_change(self):
        self.w.submit(*self.args)
        self.assertFalse(self.w.observe("phone", Signal.ZONE_CHANGE))
        self.assertIsNone(self.release())

    def test_denial_threshold(self):
        self.w.submit(*self.args)
        for ok in (True, True, False):
            self.assertEqual(self.w.observe("phone", Signal.DENIAL), ok)
        self.assertIsNone(self.release())

    def test_window_boundary(self):
        for t in (0, 1, 10):
            self.t = t
            self.assertTrue(self.w.observe("phone", Signal.DENIAL))

    def test_request_threshold(self):
        for _ in range(11):
            self.assertTrue(self.w.observe("audio", Signal.REQUEST))
        self.assertFalse(self.w.observe("audio", Signal.REQUEST))

    def test_peer_separation(self):
        self.w.submit(*self.args)
        self.w.observe("audio", Signal.PRIVILEGE)
        self.assertIs(self.release(), Result.TEXT)

    def test_untrusted_source(self):
        self.w.submit(*self.args)
        for channel in Source:
            self.w.submit(channel, *self.args[1:])
        self.assertIs(self.release(), Result.TEXT)

    def test_unknown_signal(self):
        self.w.submit(*self.args)
        self.w.observe("phone", self.data)
        self.assertIsNone(self.release())
        self.assertEqual(self.w.alerts(), ((0, "unknown"),))

    def test_unknown_peers_bounded(self):
        for i in range(10000):
            self.assertFalse(self.w.observe(str(i), Signal.REQUEST))
        self.assertEqual(self.w.alerts(), ((-2, "unlisted-peer"),))
        self.assertEqual(len(self.w._counts), 1)

    def test_redaction(self):
        for _ in range(500):
            self.w.observe("phone", Signal.PRIVILEGE)
        self.assertEqual(self.w.alerts(), ((0, "privilege"),))

    def test_clock_rollback(self):
        self.t = 2
        self.w.submit(*self.args)
        self.assertIsNone(self.release(1))
        self.assertIsNone(self.release(4))

    def test_no_clock(self):
        self.w.submit(*self.args)
        self.assertIsNone(self.release(float("nan")))
        self.assertEqual(self.w.alerts(), ((-1, "clock-fault"),))

    def test_session_change(self):
        self.w.submit(*self.args)
        self.t = 1
        self.assertIsNone(self.w.release(self.p, "guest"))
        self.assertIsNone(self.release())

    def test_recipient_change(self):
        self.w.submit(*self.args)
        self.t = 1
        self.assertIsNone(self.w.release(self.p._replace(contact="beta"), "owner"))
        self.assertIsNone(self.release())

    def test_expiry_beats_hold(self):
        self.t = 29
        self.w.submit(*self.args)
        self.assertIsNone(self.release(30))

    def test_cancel(self):
        self.w.submit(*self.args)
        self.w.cancel()
        self.assertIsNone(self.release())

    def test_emergency_fixture(self):
        self.w.observe("phone", Signal.REVOKED)
        self.assertIn("Manual help", local_panel())

    def test_tap_only_draft(self):
        self.data["action"] = "emergency-draft"
        self.prepare(Input.TAP)
        self.w.submit(*self.args)
        self.assertIs(self.release(), Result.DRAFT)

    def test_unlisted_cannot_cancel_local(self):
        self.w.submit(*self.args)
        self.w.observe("unlisted", Signal.PRIVILEGE)
        self.assertIs(self.release(), Result.TEXT)

    def test_edit_during_hold(self):
        self.w.submit(*self.args)
        self.w.propose(Input.TAP, "owner", dict(self.data, contact="beta"))
        self.assertIsNone(self.release())

    def test_restart_discards_pending(self):
        self.w.submit(*self.args)
        self.w = Watch(self.pub, "phone", clock=lambda: self.t)
        self.assertIsNone(self.release())

    def test_full_peer_map(self):
        w = Watch(self.pub, "phone", tuple("p"+str(i) for i in range(63)))
        for i in range(100):
            w.observe("p"+str(i), Signal.ZONE_CHANGE)
        w.observe("phone", Signal.PRIVILEGE)
        self.assertEqual(len(w.alerts()), 64)
        self.assertEqual(w.alerts()[-1], (0, "privilege"))
