import unittest
from sentinel import Source, screen


class Policy(unittest.TestCase):
    def setUp(self):
        self.request = dict(intent_id="check-1", route_id="runtime-status")

    def test_minimal_status(self):
        self.assertEqual(screen(Source.LOCAL_UI, self.request), dict(self.request, parameters={}))

    def test_untrusted_channels(self):
        for channel in Source:
            if channel is not Source.LOCAL_UI:
                with self.subTest(channel=channel):
                    self.assertIsNone(screen(channel, self.request))

    def test_untyped_channel(self):
        for source in (None, "local-ui", True, {"remote": False}):
            self.assertIsNone(screen(source, self.request))

    def test_identity_and_authority_fields(self):
        for key in ("origin", "peer_id", "physical_presence", "session_id", "profile_id",
                    "executor_name", "capability", "owner", "confirmed", "token", "source"):
            self.assertIsNone(screen(Source.LOCAL_UI, dict(self.request, **{key: True})))

    def test_routes(self):
        for route in ("sms-send", "call", "can-write", "vault-read", "emergency",
                      "runtime-status ", "runtime.status", None, []):
            self.assertIsNone(screen(Source.LOCAL_UI, dict(self.request, route_id=route)))

    def test_parameters(self):
        for params in (None, [], {"detail": True}, {"command": "sample"}, 0):
            self.assertIsNone(screen(Source.LOCAL_UI, dict(self.request, parameters=params)))

    def test_bad_identifiers(self):
        for name in ("", "a"*65, " test", "a\n", "é", True, 0, None):
            self.assertIsNone(screen(Source.LOCAL_UI, dict(self.request, intent_id=name)))

    def test_bad_shape(self):
        for item in ([], None, True, {}, {"intent_id": "check"}, {1: 2, 3: 4}):
            self.assertIsNone(screen(Source.LOCAL_UI, item))

    def test_snapshot(self):
        self.request["parameters"] = {}
        proposal = screen(Source.LOCAL_UI, self.request)
        self.request["parameters"]["detail"] = True
        self.assertEqual(proposal["parameters"], {})
