"""S5 offline monitor. Trusted local callbacks only. No action executors."""
from collections import deque
from enum import Enum
import math
import threading
import time

from devices import label
from review import ReviewGate, Review, Input


class Signal(Enum):
    DENIAL = "denial"
    REQUEST = "request"
    PRIVILEGE = "privilege"
    ZONE_CHANGE = "zone-change"
    REVOKED = "revoked"
    DUPLICATE = "duplicate"
    UNKNOWN = "unknown"


# Count within ten seconds. Each peer has its own counters.
LIMIT = {Signal.DENIAL: 3, Signal.REQUEST: 12}
HOLD = 1.0
WINDOW = 10.0


class Watch:
    """One local review lane. Other enrolled peers have independent alerts."""
    def __init__(self, key, local, peers=(), clock=time.monotonic):
        if type(peers) is not tuple or len(peers) > 63:
            raise ValueError("expected up to 63 additional peers")
        self._local = label(local)
        self._ids = {label(p): i for i, p in enumerate((local,) + peers)}
        if len(self._ids) != len(peers) + 1:
            raise ValueError("duplicate binding")
        self._clock = clock
        self._now = 0
        self._gate = ReviewGate(key, lambda: self._now)
        self._lock = threading.Lock()
        self._counts = {}
        self._blocked = set()
        self._alerts = deque(maxlen=64)
        self._fault = False
        self._unknown_seen = False
        self._clear()

    def _clear(self):
        self._gate.cancel()
        self._preview = self._held = None
        self._start = self._accepted = None

    def _tick(self):
        if self._fault:
            return False
        try:
            t = self._clock()
            if type(t) not in (int, float) or not math.isfinite(t) or t < self._now:
                raise ValueError()
        except Exception:
            self._fault = True
            self._clear()
            self._alerts.append((-1, "clock-fault"))
            return False
        self._now = t
        if self._start is not None and t - self._start >= 30:
            self._clear()
        return True

    def _note(self, peer, signal):
        if peer in self._blocked:
            return
        if type(signal) is not Signal:
            signal = Signal.UNKNOWN
        if signal in LIMIT:
            q = self._counts.setdefault((peer, signal), deque(maxlen=LIMIT[signal]))
            while q and self._now - q[0] >= WINDOW:
                q.popleft()
            q.append(self._now)
            if len(q) < LIMIT[signal]:
                return
        self._blocked.add(peer)
        self._alerts.append((self._ids[peer], signal.value))
        if peer == self._local:
            self._clear()

    def observe(self, peer, signal):
        """Trusted adapter supplies the affected peer. Unknown names share no state."""
        with self._lock:
            if not self._tick():
                return False
            if type(peer) is not str or len(peer) > 64 or peer not in self._ids:
                if not self._unknown_seen:
                    self._alerts.append((-2, "unlisted-peer"))
                    self._unknown_seen = True
                return False
            self._note(peer, signal)
            return peer not in self._blocked

    def alerts(self):
        with self._lock:
            return tuple(self._alerts)

    def cancel(self):
        with self._lock:
            self._clear()

    def _open(self):
        return self._tick() and self._local not in self._blocked

    def propose(self, channel, session, request):
        with self._lock:
            if not self._open() or type(channel) is not Input:
                return None
            self._clear()
            self._note(self._local, Signal.REQUEST)
            if self._local in self._blocked:
                return None
            self._preview = self._gate.propose(channel, session, request)
            if self._preview is None:
                self._note(self._local, Signal.DENIAL)
            else:
                self._start = self._now
            return self._preview

    def reviewed(self, preview, session):
        with self._lock:
            if not self._open():
                return None
            if self._held is not None:
                self._clear()
                return None
            return self._gate.reviewed(preview, session)

    def submit(self, channel, preview, session, signature):
        """Never return an action here. A second trusted submission cancels the hold."""
        with self._lock:
            if not self._open() or type(channel) is not Input:
                return
            if self._held is not None:
                self._note(self._local, Signal.DUPLICATE)
                return
            outcome = self._gate.decide(channel, preview, session, signature)
            if outcome is None:
                self._clear()
                self._note(self._local, Signal.DENIAL)
                return
            self._held = outcome
            self._accepted = self._now

    def release(self, preview, session):
        """Trusted adapter polls after the hold. Simulation result only."""
        with self._lock:
            if not self._open() or self._held is None:
                return None
            if (type(preview) is not Review or any(type(v) is not str for v in preview)
                    or preview != self._preview or type(session) is not str
                    or session != self._preview.session):
                self._clear()
                return None
            if self._now - self._accepted < HOLD:
                return None
            result = self._held
            self._clear()
            return result
