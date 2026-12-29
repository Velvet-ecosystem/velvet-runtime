import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from services.local_intent_gateway import LocalIntentGateway, IntentRoute
from sentinel import screen, Source


class Handoff(unittest.TestCase):
    def setUp(self):
        self.pipe = Mock()
        self.gateway = LocalIntentGateway(
            pipeline=self.pipe,
            identity_context=NS(body=NS(body_id="bench", surface="drive"),
                                session=NS(session_id="s1", profile=NS(profile_id="owner"))),
            routes=(IntentRoute("runtime-status", "observe", "observe.telemetry",
                                "telemetry", "runtime-status", ("detail",)),))

    def dispatch(self, source):
        proposal = screen(source, {"intent_id": "check-1", "route_id": "runtime-status"})
        if proposal is not None:
            self.gateway.submit(proposal, now=100)

    def test_local_proposal_reaches_mock_only(self):
        self.dispatch(Source.LOCAL_UI)
        self.pipe.submit.assert_called_once()
        call = self.pipe.submit.call_args.kwargs
        self.assertEqual(call["executor_name"], "runtime-status")
        self.assertEqual(call["intent"].action, "observe")
        self.assertEqual(call["parameters"], {})

    def test_other_channels_stop_before_pipeline(self):
        for source in Source:
            if source is not Source.LOCAL_UI:
                self.dispatch(source)
        self.pipe.submit.assert_not_called()
