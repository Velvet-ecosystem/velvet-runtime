"""Deterministic synthetic fixtures only. No traffic or external targets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from signature_provider import generate_test_key
import random
import unittest

from acceptance import verdict, SEED
from review import Input, ReviewGate
from sentinel import screen, Source
from watch import Signal
from emergency_demo import local_panel
import test_containment as lanes
import test_recovery as images


@contextmanager
def fixture(case):
    bench = case()
    try:
        bench.setUp()
        yield bench
    finally:
        bench.doCleanups()


class Regression(unittest.TestCase):
    def test_s1_invalid_requests(self):
        rng = random.Random(SEED)
        for i in range(2048):
            data = dict(intent_id="check", route_id="runtime-status", parameters={})
            k = rng.choice(tuple(data))
            data[k] = rng.choice([None, 0, True, [], {"extra":i}, " ", "x"*65, b"x"])
            self.assertIsNone(screen(Source.LOCAL_UI, data), i)
        self.assertIsNotNone(screen(Source.LOCAL_UI, dict(intent_id="check", route_id="runtime-status")))

    def test_s4_invalid_proposals(self):
        rng = random.Random(SEED+1)
        gate = ReviewGate(generate_test_key().public_key().public_bytes_raw())
        for i in range(2048):
            data = dict(action="text", contact="alpha", body="message")
            data[rng.choice(tuple(data))] = rng.choice([None, False, [], {}, b"test", "\x00", "", "a"*481])
            self.assertIsNone(gate.propose(Input.TAP, "owner", data), i)
        self.assertIsNotNone(gate.propose(Input.TAP, "owner", dict(action="call",contact="alpha",body="")))

    def test_repeated_valid_bursts(self):
        with ThreadPoolExecutor(16) as pool:
            for _ in range(8):
                with fixture(lanes.ContainmentTests) as b:
                    args = b.hold()
                    attempts = list(pool.map(lambda _: b.lane.submit(*args), range(31)))
                    self.assertEqual(attempts, [None]*31)
                    b.t = 1
                    self.assertIsNone(b.lane.release(args[1], "owner"))
                    self.assertIsNone(b.start())
                    self.assertIsNotNone(b.start("audio"))

    def test_unapproved_signatures(self):
        with fixture(lanes.ContainmentTests) as b:
            p = b.lane.propose(Input.TAP, "owner", b.data)
            b.lane.reviewed(p, "owner")
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda _: b.lane.submit(Input.TAP,p,"owner",bytes(64)),range(32)))
            b.t = 2
            self.assertIsNone(b.lane.release(p, "owner"))
            self.assertIsNone(b.start())

    def test_repair_keeps_quarantine_and_version(self):
        with fixture(lanes.ContainmentTests) as b, fixture(images.RecoveryTests) as r:
            pending = b.hold()[1]
            b.lane.local_signal(Signal.PRIVILEGE)
            r.d.activate(r.d.stage(r.new), images.healthy)
            r.damage()
            r.reopen().restore_offline(r.new, *r.signatures(r.new.bundle))
            self.assertEqual(r.reopen().boot(), r.new)
            with self.assertRaises(ValueError):
                r.d.stage(r.old)
            with self.assertRaises(ValueError):
                b.open_lane()
            self.assertIsNone(b.start())
            self.assertIsNotNone(b.start("audio"))
            self.assertIn("Manual help", local_panel())
            b.admin("recover")
            b.t = 2
            self.assertIsNone(b.lane.release(pending, "owner"))
            self.assertIsNotNone(b.start())

    def test_interruption_keeps_restrictions(self):
        with fixture(lanes.ContainmentTests) as b, fixture(images.RecoveryTests) as r:
            b.admin()
            state = r.d.stage(r.new)
            r.crash("before-commit", lambda hook: r.d.activate(state, images.healthy, hook))
            self.assertEqual(r.reopen().boot(), r.old)
            with self.assertRaises(ValueError):
                b.open_lane()
            self.assertIsNotNone(b.start("audio"))

    def test_ledger_rejects_missing(self):
        self.assertFalse(verdict(["a","b"],["a"],["a"],{}))

    def test_ledger_rejects_skip_or_failure(self):
        for k in ("errors","failures","skipped","unexpectedSuccesses","expectedFailures"):
            self.assertFalse(verdict(["a"],["a"],[],{k:["a"]}))

    def test_ledger_rejects_substitution(self):
        self.assertFalse(verdict(["a","b"],["a","c"],["a","c"],{}))

    def test_ledger_rejects_duplicates(self):
        self.assertFalse(verdict(["a","b"],["a","a"],["a","a"],{}))

    def test_ledger_rejects_empty(self):
        self.assertFalse(verdict([],[],[],{}))

    def test_ledger_positive(self):
        self.assertTrue(verdict(["a","b"],["b","a"],["b","a"],{}))
