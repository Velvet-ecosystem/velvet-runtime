"""S7 offline verification of inert byte bundles. No filesystem payloads or installation."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from devices import fingerprint, label, verify
from signature_provider import SUITE

PROFILE = "cr8/" + SUITE.decode("ascii")


class Component(NamedTuple):
    name: str
    version: str
    data: bytes


class Bundle(NamedTuple):
    module: str
    target: str
    sequence: int
    payload: bytes
    dependencies: tuple


class Receipt(NamedTuple):
    module: str
    sequence: int
    manifest_sha256: str
    purpose: str


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(*items):
    return json.dumps(["velvet-sentinel-s7", *items], separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def blob(data):
    if type(data) is not bytes or not 0 < len(data) <= 8 * 1024 * 1024:
        raise ValueError("invalid component size or type")
    return len(data), digest(data)


def inventory(parts):
    if type(parts) is not tuple or len(parts) > 32:
        raise ValueError("invalid component count")
    rows = []
    total = 0
    for part in parts:
        if type(part) is not Component or type(part.version) is not str or not re.fullmatch(
                r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,47}", part.version):
            raise ValueError("bad component")
        name = label(part.name)
        if rows and rows[-1][0] >= name:
            raise ValueError("requires unique sorted components")
        size, sha = blob(part.data)
        total += size
        if total > 8 * 1024 * 1024:
            raise ValueError("dependency size limit")
        rows.append((name, part.version, size, sha))
    return tuple(rows)


def manifest(bundle):
    if type(bundle) is not Bundle:
        raise ValueError("expected immutable bundle")
    if type(bundle.sequence) is not int or not 0 < bundle.sequence < 2**63:
        raise ValueError("invalid release number")
    module, target = label(bundle.module), label(bundle.target)
    rows = inventory(bundle.dependencies)
    if any(row[0] == module for row in rows):
        raise ValueError("self dependency")
    return canonical(PROFILE, "manifest", module, target, bundle.sequence, blob(bundle.payload), rows)


def signing_input(bundle, purpose):
    if type(purpose) is not str or purpose not in ("update", "repair"):
        raise ValueError("unknown purpose")
    return canonical(purpose, digest(manifest(bundle)))


def approval_input(site, message, public_key, signature):
    return canonical("owner", label(site), fingerprint(public_key), digest(message), digest(signature))


class Verifier:
    """Trusted offline policy binds each module to one developer and exact component list."""
    def __init__(self, path, site, target, owner, recovery, policy, *, minimums=None):
        self.uri = Path(path).resolve().as_uri() + "?mode=rw"
        self.site, self.target = label(site), label(target)
        self.owner, self.recovery = owner, recovery
        self.anchor = canonical(PROFILE, self.site, self.target, fingerprint(owner), fingerprint(recovery))
        if owner == recovery or type(policy) is not dict or not 1 <= len(policy) <= 64:
            raise ValueError("invalid trust configuration")
        if minimums is None:
            minimums = {name: 1 for name in policy}
        if (type(minimums) is not dict or minimums.keys() != policy.keys()
                or any(type(n) is not int or not 0 < n < 2**63 for n in minimums.values())):
            raise ValueError("one positive release floor per module required")
        self.minimums = MappingProxyType(minimums.copy())
        pins = {}
        for name, (developer, components) in policy.items():
            fingerprint(developer)
            if developer in (owner, recovery):
                raise ValueError("separate signer required")
            pins[label(name)] = (developer, inventory(components))
        self.policy = MappingProxyType(pins)

    def _pin(self, module):
        developer, dependencies = self.policy[module]
        return digest(canonical(PROFILE, module, fingerprint(developer), dependencies))

    def require_policy(self, db, module):
        if db.execute("SELECT value FROM anchor").fetchall() != [(self.anchor,)]:
            raise ValueError("wrong trust store")
        rows = db.execute("SELECT pin,minimum FROM cr8_policy WHERE module=?", (module,)).fetchall()
        if rows != [(self._pin(module), self.minimums[module])]:
            raise ValueError("release policy differs from provisioned policy")

    @classmethod
    def provision(cls, path, *args, minimums=None):
        obj = cls(path, *args, minimums=minimums)
        with Path(path).open("xb"):
            pass
        Path(path).chmod(0o600)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE anchor(value BLOB NOT NULL)")
            db.execute("INSERT INTO anchor VALUES (?)", (obj.anchor,))
            db.execute("""CREATE TABLE cr8_policy(module TEXT PRIMARY KEY,
                        pin TEXT NOT NULL, minimum INTEGER NOT NULL)""")
            db.executemany("INSERT INTO cr8_policy VALUES (?,?,?)",
                           [(m, obj._pin(m), obj.minimums[m]) for m in obj.policy])
            db.execute("""CREATE TABLE releases(module TEXT PRIMARY KEY,
                        seq INTEGER NOT NULL, sha TEXT NOT NULL)""")
            db.executemany("INSERT INTO releases VALUES (?,0,'')", [(m,) for m in obj.policy])
        return obj

    def authenticate(self, bundle, purpose, signature, consent):
        msg = signing_input(bundle, purpose)
        if bundle.target != self.target or bundle.module not in self.policy:
            raise ValueError("unapproved target or module")
        if bundle.sequence < self.minimums[bundle.module]:
            raise ValueError("below release floor")
        dev, pins = self.policy[bundle.module]
        if inventory(bundle.dependencies) != pins:
            raise ValueError("inventory differs from local policy")
        signer = dev if purpose == "update" else self.recovery
        verify(signer, signature, msg)
        verify(self.owner, consent, approval_input(self.site, msg, signer, signature))
        return digest(manifest(bundle))

    def check(self, bundle, purpose, signature, consent):
        sha = self.authenticate(bundle, purpose, signature, consent)
        with closing(sqlite3.connect(self.uri, uri=True, timeout=2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.require_policy(db, bundle.module)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name IN ('slots','settings','cr8_guard')").fetchone():
                raise ValueError("recovery history requires transactional activation")
            row = db.execute("SELECT seq,sha FROM releases WHERE module=?", (bundle.module,)).fetchone()
            if (row is None or type(row[0]) is not int or row[0] < 0 or type(row[1]) is not str
                    or (row[1] != "" if row[0] == 0 else not re.fullmatch("[0-9a-f]{64}", row[1]))):
                raise ValueError("missing or invalid history")
            if purpose == "repair":
                if row != (bundle.sequence, sha):
                    raise ValueError("repair differs from current accepted release")
            else:
                if bundle.sequence <= row[0]:
                    raise ValueError("stale or duplicate release")
                db.execute("UPDATE releases SET seq=?,sha=? WHERE module=?",
                           (bundle.sequence, sha, bundle.module))
        return Receipt(bundle.module, bundle.sequence, sha, purpose)
