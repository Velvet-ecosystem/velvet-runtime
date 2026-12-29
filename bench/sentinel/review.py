"""S4 bench only. No phone APIs, actual addresses, execution tokens or network."""
import math
import secrets
import threading
import time
import unicodedata
from enum import Enum
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature
from devices import encode, fingerprint, label, verify


class Input(Enum):
    TAP = "trusted-tap"
    VOICE = "trusted-live-voice"


class Review(NamedTuple):
    nonce: str
    session: str
    action: str
    contact: str
    destination: str
    body: str


class Result(Enum):
    CALL = "simulated-call"
    TEXT = "simulated-text"
    DRAFT = "simulated-open-composer"


# Synthetic address tokens only. No real contact resolver.
_ADDRESSES = {"alpha": "fixture-a", "beta": "fixture-b"}
_ACTIONS = {"call": Result.CALL, "text": Result.TEXT, "emergency-draft": Result.DRAFT}


def approval(review, channel, challenge):
    return encode("s4-confirm", channel.value, challenge, *review)


def valid_body(s):
    return (type(s) is str and 0 < len(s) <= 480 and s == s.strip()
            and s.isprintable() and unicodedata.normalize("NFC", s) == s)


class ReviewGate:
    """Trusted adapter owns session lifecycle, entry source and readback callback."""
    def __init__(self, public_key, clock=time.monotonic):
        fingerprint(public_key)
        self._key = public_key
        self._clock = clock
        self._lock = threading.Lock()
        self._clear()

    def _clear(self):
        self._review = None
        self._ready = None
        self._start = None

    def cancel(self):
        with self._lock:
            self._clear()

    def propose(self, channel, session, request):
        with self._lock:
            if type(channel) is not Input:
                return None
            self._clear()  # even an invalid local edit supersedes the old preview
            try:
                label(session)
            except ValueError:
                return None
            if type(request) is not dict or len(request) != 3:
                return None
            data = request.copy()
            if any(type(k) is not str for k in data) or set(data) != {"action", "contact", "body"}:
                return None
            a, c, b = data["action"], data["contact"], data["body"]
            if type(a) is not str or a not in _ACTIONS or type(c) is not str or c not in _ADDRESSES:
                return None
            if a == "emergency-draft" and channel is not Input.TAP:
                return None
            if type(b) is not str or (b != "" if a == "call" else not valid_body(b)):
                return None
            self._start = self._clock()
            self._review = Review(secrets.token_hex(32), session, a, c, _ADDRESSES[c], b)
            return self._review

    def _matches(self, preview, session):
        if self._review is None:
            return False
        elapsed = self._clock() - self._start
        return (math.isfinite(elapsed) and 0 <= elapsed < 30
                and type(session) is str and session == self._review.session
                and type(preview) is Review and all(type(x) is str for x in preview)
                and preview == self._review)

    def reviewed(self, preview, session):
        # Only the trusted readback/display completion callback may invoke this.
        with self._lock:
            if not self._matches(preview, session):
                self._clear()
                return None
            self._ready = secrets.token_hex(32)
            return self._ready

    def decide(self, channel, preview, session, signature):
        with self._lock:
            if type(channel) is not Input:
                return None
            try:
                if not self._ready or not self._matches(preview, session):
                    return None
                if preview.action == "emergency-draft" and channel is not Input.TAP:
                    return None
                verify(self._key, signature, approval(preview, channel, self._ready))
                return _ACTIONS[preview.action]
            except InvalidSignature:
                return None
            finally:
                self._clear()
