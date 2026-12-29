"""Single-dispatcher offline bench. No transport, Runtime calls or capability grants."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def encode(*fields):
    return json.dumps(["velvet-sentinel-s2", *fields], separators=(",", ":")).encode("ascii")


def label(s):
    if type(s) is not str or not re.fullmatch("[a-z][a-z0-9-]{0,63}", s):
        raise ValueError("invalid identifier")
    return s


def fingerprint(key):
    if type(key) is not bytes or len(key) != 32:
        raise ValueError("expected raw Ed25519 public key")
    return hashlib.sha256(key).hexdigest()


def enrollment(site, peer, key, scope):
    if type(scope) is not str or scope not in ("observe", "disabled"):
        raise ValueError("invalid scope")
    return encode("enroll", label(site), label(peer), fingerprint(key), scope)


def revocation(site, peer):
    return encode("revoke", label(site), label(peer))


def verify(key, sig, message):
    if type(sig) is not bytes or len(sig) != 64:
        raise InvalidSignature()
    Ed25519PublicKey.from_public_bytes(key).verify(sig, message)


class Observation(NamedTuple):
    peer: str
    key_id: str
    session: str
    intent: str
    route: str
    remote: bool
    physical_presence: bool


class Registry:
    def __init__(self, path, site, owner, clock=time.monotonic):
        self.site = label(site)
        self.owner = owner
        self.anchor = fingerprint(owner)
        self.uri = Path(path).resolve().as_uri() + "?mode=rw"
        self.clock = clock
        self.pending = {}
        with closing(self.connect()):
            pass

    @classmethod
    def provision(cls, path, site, owner):
        # Explicit, exclusive creation. Opening a missing registry never resets it.
        anchor = fingerprint(owner)
        label(site)
        with Path(path).open("xb"):
            pass
        Path(path).chmod(0o600)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE root(site TEXT, owner TEXT)")
            db.execute("INSERT INTO root VALUES (?,?)", (site, anchor))
            db.execute("""CREATE TABLE peers(peer TEXT PRIMARY KEY, pub BLOB UNIQUE,
                        scope TEXT, approval BLOB, revoked INTEGER DEFAULT 0)""")
        return cls(path, site, owner)

    def connect(self):
        db = sqlite3.connect(self.uri, uri=True, timeout=0.2)
        try:
            if db.execute("SELECT * FROM root").fetchall() != [(self.site, self.anchor)]:
                raise ValueError("registry mismatch")
            return db
        except Exception:
            db.close()
            raise

    def enroll(self, peer, pub, scope, approval, possession):
        msg = enrollment(self.site, peer, pub, scope)
        if pub == self.owner:
            raise ValueError("owner key reserved")
        verify(self.owner, approval, msg)
        verify(pub, possession, b"device-proof/" + msg)
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO peers(peer,pub,scope,approval) VALUES(?,?,?,?)",
                       (peer, pub, scope, approval))

    def revoke(self, peer, signature):
        verify(self.owner, signature, revocation(self.site, peer))
        with closing(self.connect()) as db, db:
            if db.execute("UPDATE peers SET revoked=1 WHERE peer=?", (peer,)).rowcount != 1:
                raise ValueError("unknown peer")

    def active(self, db, peer):
        row = db.execute("SELECT pub,scope,approval FROM peers WHERE peer=? AND revoked=0",
                         (peer,)).fetchone()
        if not row or row[1] != "observe":
            raise ValueError("inactive")
        pub, scope, approval = row
        verify(self.owner, approval, enrollment(self.site, peer, pub, scope))
        return pub

    def admission(self, db, peer):
        # Legacy S2 fixtures have no generation. S6 overrides this hook.
        if db.execute("PRAGMA user_version").fetchone()[0] != 0:
            raise ValueError("protected registry requires S6")
        return self.active(db, peer), None

    def challenge(self, peer, session, intent):
        # session is supplied by a trusted bench adapter, never the request body.
        try:
            label(peer), label(session), label(intent)
            now = self.clock()
            self.pending = {k:v for k,v in self.pending.items() if 0 <= now-v[0] < 30}
            if len(self.pending) >= 64:
                return None
            with closing(self.connect()) as db:
                db.execute("BEGIN")
                pub, generation = self.admission(db, peer)
            nonce = secrets.token_hex(32)
            msg = encode("observe", self.site, peer, fingerprint(pub), session,
                         intent, "runtime-status", nonce)
            self.pending[nonce] = (now, peer, pub, session, intent, msg, generation)
            return nonce, msg
        except (sqlite3.Error, ValueError, InvalidSignature):
            return None

    def finish(self, nonce, session, signature):
        if type(nonce) is not str or len(nonce) != 64:
            return None
        item = self.pending.pop(nonce, None)
        if item is None:
            return None
        start, peer, pub, bound, intent, msg, generation = item
        try:
            if label(session) != bound:
                return None
            verify(pub, signature, msg)
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if self.admission(db, peer) != (pub, generation) or not 0 <= self.clock()-start < 30:
                    return None
                return Observation(peer, fingerprint(pub), bound, intent,
                                   "runtime-status", True, False)
        except (sqlite3.Error, ValueError, InvalidSignature):
            return None
