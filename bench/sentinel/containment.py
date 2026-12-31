"""Offline S6. Local trusted code only. No network, hardware or real actions."""
from contextlib import closing
import secrets
import sqlite3
import threading
import time

from cryptography.exceptions import InvalidSignature
from devices import Registry, label, encode, verify, fingerprint
from watch import Watch, Signal


def fresh():
    return secrets.token_hex(32)


class ProtectedRegistry(Registry):
    def initialize(self, *, recovery_key=None, recovery_consent=None):
        """Explicit single installation for an already enrolled bench database."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] != 0:
                raise ValueError("already initialized")
            if recovery_key is not None or recovery_consent is not None:
                from rotation import install
                install(db, self.site, self.owner, recovery_key, recovery_consent)
            db.execute("PRAGMA user_version=6")
            db.execute("""CREATE TABLE containment(
                peer TEXT PRIMARY KEY REFERENCES peers(peer),
                generation TEXT NOT NULL, reason TEXT NOT NULL)""")
            for (peer,) in db.execute("SELECT peer FROM peers"):
                db.execute("INSERT INTO containment VALUES(?,?,?)", (peer, fresh(), ""))

    def status(self, db, peer):
        if db.execute("PRAGMA user_version").fetchone()[0] != 6:
            raise ValueError("incorrect schema")
        row = db.execute("SELECT generation,reason FROM containment WHERE peer=?",
                         (label(peer),)).fetchone()
        if not row or type(row[0]) is not str or len(row[0]) != 64 or type(row[1]) is not str:
            raise ValueError("missing containment state")
        return row

    def admission(self, db, peer):
        pub = self.active(db, peer)
        generation, reason = self.status(db, peer)
        if reason:
            raise ValueError("quarantined")
        return pub, generation

    def _command(self, db, peer, action):
        pub = self.active(db, label(peer))
        generation, reason = self.status(db, peer)
        if (action, bool(reason)) not in (("isolate", False), ("recover", True)):
            raise ValueError("invalid transition")
        return encode("s6", self.site, action, peer, fingerprint(pub), generation, reason)

    def command(self, peer, action):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            return self._command(db, peer, action)

    def apply(self, peer, action, signature):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            verify(self.owner, signature, self._command(db, peer, action))
            self._rotate(db, peer, "owner" if action == "isolate" else "")

    def _rotate(self, db, peer, reason):
        if db.execute("UPDATE containment SET generation=?,reason=? WHERE peer=?",
                      (fresh(), reason, peer)).rowcount != 1:
            raise ValueError("missing binding")


class LocalLane:
    """One fixed local surface. Signals must originate in its trusted dispatcher."""
    def __init__(self, registry, peer, review_key, clock=time.monotonic):
        if type(registry) is not ProtectedRegistry:
            raise TypeError("requires ProtectedRegistry")
        self._reg = registry
        self._peer = label(peer)
        self._watch = Watch(review_key, peer, clock=clock)
        self._lock = threading.Lock()
        self._failed = False
        with closing(registry.connect()) as db, db:
            db.execute("BEGIN")
            self._binding = registry.admission(db, peer)
            if review_key in (registry.owner, self._binding[0]):
                raise ValueError("separate review key required")

    @property
    def stopped(self):
        return self._failed

    def cancel(self):
        with self._lock:
            self._watch.cancel()

    def _run(self, method, *args):
        with self._lock:
            if self._failed:
                return None
            try:
                with closing(self._reg.connect()) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    if self._reg.admission(db, self._peer) != self._binding:
                        raise ValueError("old lane")
                    result = method(*args)
                    alerts = self._watch.alerts()
                    if alerts:
                        self._reg._rotate(db, self._peer, alerts[-1][1])
                        self._watch.cancel()
                        self._failed = True
                        return None
                    return result
            except (sqlite3.Error, InvalidSignature, ValueError):
                self._watch.cancel()
                self._failed = True
                return None

    def local_signal(self, signal):
        # Never accept a remote allegation or a caller-selected victim.
        if type(signal) is not Signal:
            raise TypeError("requires trusted local signal")
        self._run(self._watch.observe, self._peer, signal)

    def propose(self, channel, session, data):
        return self._run(self._watch.propose, channel, session, data)

    def reviewed(self, preview, session):
        return self._run(self._watch.reviewed, preview, session)

    def submit(self, channel, preview, session, signature):
        self._run(self._watch.submit, channel, preview, session, signature)

    def release(self, preview, session):
        return self._run(self._watch.release, preview, session)
