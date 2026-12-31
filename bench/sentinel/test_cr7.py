import unittest

from cr6 import REQUEST, RESPONSE
from cr7_bench import measure, summary, transfer
from cr7_frames import MAX_REQUEST, REPLY_SIZE, receive


class Resources(unittest.TestCase):
    def setUp(self):
        self.reply = RESPONSE + b"a"*64 + bytes(REPLY_SIZE-69)
        self.request = REQUEST + b"b"*64 + bytes(MAX_REQUEST-69)

    def test_payload_boundaries(self):
        for payload in (1, 20, 244, 1024, REPLY_SIZE):
            self.assertEqual(transfer(self.request, REQUEST, payload), self.request)
            self.assertEqual(transfer(self.reply, RESPONSE, payload), self.reply)

    def test_preflight(self):
        def untouched():
            self.fail("consumed input before validating size")
            yield b""

        for kind, length in ((REQUEST, MAX_REQUEST+1), (REQUEST, 69),
                             (REQUEST, True), (RESPONSE, REPLY_SIZE-1),
                             (RESPONSE, 10**30), (b"other", REPLY_SIZE)):
            with self.assertRaises(ValueError):
                receive(kind, length, untouched(), 20)

    def test_incomplete_and_extra(self):
        for parts in ([self.reply[:-1]], [self.reply, b"x"], [b"", self.reply],
                      [self.reply+b"x"], [bytearray(self.reply)]):
            with self.assertRaises(ValueError):
                receive(RESPONSE, REPLY_SIZE, parts, REPLY_SIZE)

    def test_wrong_header(self):
        for frame in (REQUEST+self.reply[5:], RESPONSE+b"!"+self.reply[6:]):
            with self.assertRaises(ValueError):
                transfer(frame, RESPONSE, 20)

    def test_chunk_budget(self):
        with self.assertRaises(ValueError):
            receive(RESPONSE, REPLY_SIZE, [self.reply], 244)
        for value in (False, 0, -1, 1.0, REPLY_SIZE+1):
            with self.assertRaises(ValueError):
                measure(value, 1)

    def test_run_bounds(self):
        for value in (True, 0, 2049, 1.0):
            with self.assertRaises(ValueError):
                measure(20, value)

    def test_nearest_rank(self):
        self.assertEqual(summary(list(range(20000, 0, -1000))),
                         {"p50": 10, "p95": 19, "max": 20})

    def test_signed_across_batches(self):
        report = measure(20, 33)
        self.assertFalse(report["deployment_authorized"])
        self.assertFalse(report["network"])
        self.assertTrue(report["simulated_idle"])
        self.assertEqual(report["rounds"], 33)
        self.assertEqual(report["reply_chunks"], 169)
        self.assertEqual(report["request_chunks"], 16)
        self.assertEqual(report["reply_bytes"], 3378)
        self.assertGreater(report["registry_bytes"], 0)
        self.assertGreater(report["stage_us"]["total"]["p95"], 0)
