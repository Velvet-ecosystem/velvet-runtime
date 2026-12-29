"""Offline logical connections. One dedicated S2 registry per dispatcher."""
from collections import deque
from enum import Enum
import math
import threading

from devices import label


class Zone(Enum):
    HIVE = "hive"
    MOBILE = "mobile"
    HOME = "home"


ENDPOINT = ("founder", "runtime-status")
PER_PEER = 2
TOTAL = 16
WINDOW = 10
BURST = 4
GLOBAL_BURST = 32


class Isolation:
    def __init__(self, registry, bindings):
        if type(bindings) is not dict or not 1 <= len(bindings) <= 64:
            raise ValueError("expected 1 to 64 fixed bindings")
        if registry.pending:
            raise ValueError("requires a fresh dispatcher")
        self._zones = {}
        for peer, zone in bindings.items():
            if type(zone) is not Zone:
                raise ValueError("expected a trusted ingress zone")
            self._zones[label(peer)] = zone
        self._registry = registry
        self._lock = threading.Lock()
        self._last = None
        self._starts = {p: deque() for p in self._zones}
        self._all = deque()

    def _tick(self):
        now = self._registry.clock()
        if (type(now) not in (int, float) or not math.isfinite(now)
                or (self._last is not None and now < self._last)):
            self._registry.pending.clear()
            return None
        self._last = now
        pending = self._registry.pending
        for key, row in list(pending.items()):
            if not 0 <= now - row[0] < 30:
                del pending[key]
        return now

    def _bound(self, peer, zone):
        return type(peer) is str and type(zone) is Zone and self._zones.get(peer) is zone

    def begin(self, peer, zone, session, intent, target, route):
        """Trusted adapter supplies peer, zone and session separately from request data."""
        with self._lock:
            if (not self._bound(peer, zone) or type(target) is not str
                    or type(route) is not str or (target, route) != ENDPOINT):
                return None
            now = self._tick()
            if now is None:
                return None
            local = self._starts[peer]
            for queue in (local, self._all):
                while queue and now - queue[0] >= WINDOW:
                    queue.popleft()
            pending = self._registry.pending
            if (len(local) >= BURST or len(self._all) >= GLOBAL_BURST
                    or len(pending) >= TOTAL
                    or sum(row[1] == peer for row in pending.values()) >= PER_PEER):
                return None
            local.append(now)
            self._all.append(now)
            return self._registry.challenge(peer, session, intent)

    def finish(self, peer, zone, session, nonce, signature):
        with self._lock:
            if (not self._bound(peer, zone) or type(nonce) is not str
                    or len(nonce) != 64 or self._tick() is None):
                return None
            row = self._registry.pending.get(nonce)
            if not row or row[1] != peer or type(session) is not str or session != row[3]:
                return None
            return self._registry.finish(nonce, session, signature)

    def isolate(self, peer, owner_signature):
        """Permanent S2 revocation. Raise on failure so operators see an unconfirmed action."""
        with self._lock:
            self._registry.revoke(peer, owner_signature)
            for nonce, row in list(self._registry.pending.items()):
                if row[1] == peer:
                    del self._registry.pending[nonce]
