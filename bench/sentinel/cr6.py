"""Offline CR6 status exchange. Only trusted local code supplies transport bindings."""
import re

from containment import ProtectedRegistry
from devices import encode, label
from isolation import ENDPOINT, Isolation, Zone
from signature_provider import SIGNATURE_SIZE, fingerprint

# A surface is a local routing choice. No hardware facts or role claims on the wire.
ZONES = {"android": Zone.MOBILE, "ios": Zone.MOBILE, "wearable": Zone.MOBILE,
         "home": Zone.HOME, "hive": Zone.HIVE}
REQUEST = b"VCR6Q"
RESPONSE = b"VCR6R"
MAX_MESSAGE = 512
NONCE = re.compile(b"[0-9a-f]{64}")


def expected(site, peer, pub, session, intent, nonce):
    if type(nonce) is not bytes or not NONCE.fullmatch(nonce):
        raise ValueError("bad nonce")
    return encode("cr6-ml-dsa-65", "observe", ENDPOINT[0], label(site), label(peer), fingerprint(pub),
                  label(session), label(intent), ENDPOINT[1], nonce.decode("ascii"))


def respond(frame, site, peer, pub, session, intent, sign):
    """Reconstruct the only permitted message before invoking the local signer."""
    if (type(frame) is not bytes or not 69 < len(frame) <= 69 + MAX_MESSAGE
            or not frame.startswith(REQUEST)):
        raise ValueError("invalid challenge")
    nonce = frame[5:69]
    message = expected(site, peer, pub, session, intent, nonce)
    if frame[69:] != message:
        raise ValueError("unexpected challenge context")
    signature = sign(message)
    if type(signature) is not bytes or len(signature) != SIGNATURE_SIZE:
        raise ValueError("invalid provider response")
    return RESPONSE + nonce + signature


class StatusRegistry(ProtectedRegistry):
    @staticmethod
    def _trust_id(owner):
        # A generic S2/S6 dispatcher must never open a CR6 trust store.
        return "cr8/cr6-ml-dsa-65/" + fingerprint(owner)

    def _observation(self, peer, pub, session, intent, nonce):
        return expected(self.site, peer, pub, session, intent, nonce.encode("ascii"))


class Founder:
    def __init__(self, registry, surfaces):
        if type(registry) is not StatusRegistry:
            raise TypeError("requires dedicated CR6 status registry")
        if type(surfaces) is not dict or any(type(s) is not str or s not in ZONES
                                            for s in surfaces.values()):
            raise ValueError("unknown surface")
        self._surfaces = surfaces.copy()
        self._gate = Isolation(registry, {p: ZONES[s] for p, s in surfaces.items()})

    def _bound(self, peer, surface):
        return (type(peer) is str and type(surface) is str
                and self._surfaces.get(peer) == surface)

    def begin(self, peer, surface, session, intent):
        if not self._bound(peer, surface):
            return None
        pair = self._gate.begin(peer, ZONES[surface], session, intent, *ENDPOINT)
        if pair is None:
            return None
        nonce, message = pair
        if len(message) > MAX_MESSAGE:
            return None
        return REQUEST + nonce.encode("ascii") + message

    def finish(self, peer, surface, session, frame):
        if (not self._bound(peer, surface) or type(frame) is not bytes
                or len(frame) != 69 + SIGNATURE_SIZE or not frame.startswith(RESPONSE)
                or not NONCE.fullmatch(frame[5:69])):
            return None
        return self._gate.finish(peer, ZONES[surface], session, frame[5:69].decode("ascii"),
                                 frame[69:])
