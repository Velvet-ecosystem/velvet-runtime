"""S8 single-module simulation. The only persistent object is a private bench DB."""
from contextlib import contextmanager, closing
from typing import NamedTuple
import re
import secrets
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from devices import verify
from integrity import Verifier, Bundle, canonical, manifest, digest


class Image(NamedTuple):
    bundle: Bundle
    config: bytes
    signature: bytes
    consent: bytes
    config_approval: bytes


def binding(site, bundle):
    return canonical("s8-config", site, digest(manifest(bundle)))


def config_input(site, bundle, config):
    if type(config) is not bytes or not 0 < len(config) <= 65536:
        raise ValueError("invalid configuration")
    return canonical("s8-settings", digest(binding(site, bundle)), digest(config))


def noop(point):
    pass


class Checkpoint(NamedTuple):
    installation: str
    sequence: int
    manifest_sha256: str
    config_sha256: str


class Recovery:
    def __init__(self, verifier, components, key, *, checkpoint_reader=None):
        if len(verifier.policy) != 1 or type(key) is not bytes or len(key) != 32:
            raise ValueError("one module and a dedicated 32-byte backup key required")
        self.v = verifier
        self.module = next(iter(verifier.policy))
        self.components = components
        self.box = AESGCM(key)
        if checkpoint_reader is not None and not callable(checkpoint_reader):
            raise ValueError("expected trusted local checkpoint reader")
        self._reader = checkpoint_reader
        self.installation = digest(canonical(
            "cr8-history", digest(verifier.anchor), verifier._pin(self.module),
            verifier.minimums[self.module]))

    @classmethod
    def create(cls, path, site, target, owner, recovery, module, developer, components, key, *,
               minimum=1, checkpoint_reader=None):
        v = Verifier.provision(path, site, target, owner, recovery,
                               {module: (developer, components)}, minimums={module: minimum})
        obj = cls(v, components, key, checkpoint_reader=checkpoint_reader)
        with obj.tx() as db:
            db.execute("""CREATE TABLE slots(role TEXT PRIMARY KEY, seq INTEGER,
                       payload BLOB, sealed BLOB, sig BLOB, consent BLOB, approval BLOB)""")
            db.execute("CREATE TABLE settings(sha TEXT NOT NULL)")
            db.execute("INSERT INTO settings VALUES ('')")
            db.execute("CREATE TABLE cr8_guard(required INTEGER NOT NULL)")
            db.execute("INSERT INTO cr8_guard VALUES (?)", (int(checkpoint_reader is not None),))
        return obj

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.v.uri, uri=True, timeout=3)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            self.v.require_policy(db, self.module)
            yield db

    def _state(self, db):
        rows = db.execute("SELECT r.seq,r.sha,s.sha FROM releases r CROSS JOIN settings s WHERE r.module=?", (self.module,)).fetchall()
        if len(rows) != 1:
            raise ValueError("missing state")
        n, h, c = rows[0]
        if type(n) is not int or n < 0 or (n == 0 and (h or c)) or (n and
                any(type(x) is not str or len(x) != 64 for x in (h, c))):
            raise ValueError("invalid state")
        if n == 0 and db.execute("SELECT 1 FROM slots WHERE role!='stage'").fetchone():
            raise ValueError("inconsistent initial state")
        mode = db.execute("SELECT required FROM cr8_guard").fetchall()
        if mode != [(int(self._reader is not None),)]:
            raise ValueError("checkpoint mode mismatch")
        if self._reader is not None:
            floor = self._reader(self.installation)
            if (type(floor) is not Checkpoint or floor.installation != self.installation
                    or type(floor.sequence) is not int or not 0 <= floor.sequence <= n
                    or any(type(x) is not str or (x != "" if floor.sequence == 0
                           else not re.fullmatch("[0-9a-f]{64}", x)) for x in floor[2:])
                    or (floor.sequence == n and floor[2:] != (h, c))):
                raise ValueError("missing, invalid or newer external checkpoint")
        return rows[0]

    def checkpoint(self):
        """Export verified state for a trusted independent monotonic store."""
        with self.tx() as db:
            state = self._state(db)
            if not state[0] or self._read(db, "active")[1] != state:
                raise ValueError("no verified active release")
            return Checkpoint(self.installation, *state)

    def _validate(self, image):
        b, config, sig, consent, approval = image
        sha = self.v.authenticate(b, "update", sig, consent)
        if b.dependencies != self.components:
            raise ValueError("dependency snapshot mismatch")
        verify(self.v.owner, approval, config_input(self.v.site, b, config))
        return b.sequence, sha, digest(config)

    def _read(self, db, role):
        row = db.execute("SELECT seq,payload,sealed,sig,consent,approval FROM slots WHERE role=?",
                         (role,)).fetchone()
        if row is None:
            raise ValueError("missing slot")
        seq, payload, sealed, sig, consent, approval = row
        b = Bundle(self.module, self.v.target, seq, payload, self.components)
        if type(sealed) is not bytes or not 29 <= len(sealed) <= 65564:
            raise ValueError("invalid backup size")
        config = self.box.decrypt(sealed[:12], sealed[12:], binding(self.v.site, b))
        image = Image(b, config, sig, consent, approval)
        return image, self._validate(image)

    def _copy(self, db, source, target):
        db.execute("""INSERT OR REPLACE INTO slots
            SELECT ?,seq,payload,sealed,sig,consent,approval FROM slots WHERE role=?""",
                   (target, source))

    def stage(self, image, checkpoint=noop):
        if type(image) is not Image:
            raise ValueError("immutable image required")
        state = self._validate(image)
        b = image.bundle
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.box.encrypt(nonce, image.config, binding(self.v.site, b))
        with self.tx() as db:
            current = self._state(db)
            if state[0] <= current[0]:
                raise ValueError("downgrade or replay")
            if current[0] and self._read(db, "active")[1] != current:
                raise ValueError("repair active first")
            staged = db.execute("SELECT seq FROM slots WHERE role='stage'").fetchone()
            if staged and (type(staged[0]) is not int or staged[0] > b.sequence):
                raise ValueError("cannot replace a newer staged release")
            db.execute("INSERT OR REPLACE INTO slots VALUES('stage',?,?,?,?,?,?)",
                       (b.sequence, b.payload, sealed, *image[2:]))
            checkpoint("stage-write")
        checkpoint("stage-commit")
        return state

    def activate(self, expected, health, checkpoint=noop):
        # health is a trusted bench callback over inert bytes only.
        with self.tx() as db:
            current = self._state(db)
            image, state = self._read(db, "stage")
            if expected != state or state[0] <= current[0]:
                raise ValueError("wrong candidate")
            if current[0] and self._read(db, "active")[1] != current:
                raise ValueError("repair active first")
            if health(image) is not True:
                raise ValueError("candidate failed health check")
            checkpoint("health")
            self._copy(db, "stage", "active")
            checkpoint("active-write")
            self._copy(db, "stage", "backup")
            checkpoint("backup-write")
            db.execute("UPDATE releases SET seq=?,sha=? WHERE module=?", (*state[:2], self.module))
            db.execute("UPDATE settings SET sha=?", (state[2],))
            db.execute("DELETE FROM slots WHERE role='stage'")
            if any(self._read(db, role)[1] != state for role in ("active", "backup")):
                raise ValueError("readback mismatch")
            checkpoint("before-commit")
        checkpoint("after-commit")

    def boot(self):
        with self.tx() as db:
            state = self._state(db)
            image, actual = self._read(db, "active")
            if actual != state:
                raise ValueError("wrong active release or settings")
            return image

    def restore(self, recovery_signature, owner_consent, checkpoint=noop):
        with self.tx() as db:
            image, actual = self._read(db, "backup")
            if actual != self._state(db):
                raise ValueError("backup differs from committed state")
            self.v.authenticate(image.bundle, "repair", recovery_signature, owner_consent)
            self._copy(db, "backup", "active")
            db.execute("DELETE FROM slots WHERE role='stage'")
            checkpoint("repair-write")
            if self._read(db, "active")[1] != actual:
                raise ValueError("failed repair")
        checkpoint("repair-commit")

    def restore_offline(self, image, recovery_signature, owner_consent, checkpoint=noop):
        """Trusted adapter supplies the external image in memory. Never import history."""
        if type(image) is not Image:
            raise ValueError("immutable image required")
        actual = self._validate(image)
        b = image.bundle
        self.v.authenticate(b, "repair", recovery_signature, owner_consent)
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.box.encrypt(nonce, image.config, binding(self.v.site, b))
        with self.tx() as db:
            if actual != self._state(db):
                raise ValueError("external copy differs from committed state")
            db.execute("INSERT OR REPLACE INTO slots VALUES('backup',?,?,?,?,?,?)",
                       (b.sequence, b.payload, sealed, *image[2:]))
            checkpoint("external-backup")
            self._copy(db, "backup", "active")
            db.execute("DELETE FROM slots WHERE role='stage'")
            if any(self._read(db, role)[1] != actual for role in ("active", "backup")):
                raise ValueError("external repair failed")
        checkpoint("external-commit")
