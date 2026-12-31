"""Offline CR5 device rollover. Only a trusted local dispatcher calls these APIs."""
from contextlib import closing

from devices import encode, enrollment, fingerprint, label, verify


def recovery_pin(site, owner, recovery):
    if owner == recovery:
        raise ValueError("separate recovery key required")
    return encode("cr5-pin", label(site), fingerprint(owner), fingerprint(recovery))


def install(db, site, owner, recovery, consent):
    """Called inside the one-time S6 initialization transaction."""
    verify(owner, consent, recovery_pin(site, owner, recovery))
    if db.execute("SELECT 1 FROM peers WHERE pub=?", (recovery,)).fetchone():
        raise ValueError("device cannot be recovery authority")
    db.execute("CREATE TABLE cr5_pin(pub BLOB NOT NULL, consent BLOB NOT NULL)")
    db.execute("INSERT INTO cr5_pin VALUES(?,?)", (recovery, consent))
    db.execute("CREATE TABLE cr5_retired(pub BLOB PRIMARY KEY NOT NULL)")
    db.execute("""CREATE TRIGGER cr5_enrollment BEFORE INSERT ON peers
                  WHEN NEW.pub IN (SELECT pub FROM cr5_retired)
                    OR NEW.pub IN (SELECT pub FROM cr5_pin)
                  BEGIN SELECT RAISE(ABORT, 'reserved key'); END""")


def _plan(db, registry, peer, replacement, mode):
    old = registry.active(db, label(peer))
    generation, reason = registry.status(db, peer)
    if type(mode) is not str or mode != ("recover" if reason else "rotate"):
        raise ValueError("recovery requires isolation, rotation requires active status")
    [(recovery, consent)] = db.execute("SELECT pub,consent FROM cr5_pin").fetchall()
    verify(registry.owner, consent, recovery_pin(registry.site, registry.owner, recovery))
    approval = enrollment(registry.site, peer, replacement, "observe")
    if replacement in (registry.owner, recovery) or db.execute(
            "SELECT 1 FROM peers WHERE pub=? UNION ALL SELECT 1 FROM cr5_retired WHERE pub=?",
            (replacement, replacement)).fetchone():
        raise ValueError("key already bound or reserved")
    message = encode("cr5", registry.site, fingerprint(registry.owner), fingerprint(recovery),
                     peer, mode, generation, reason, fingerprint(old),
                     fingerprint(replacement), "observe")
    return message, approval, old, recovery, reason


def prepare(registry, peer, replacement, mode):
    """Return the exact transition and continuing enrollment messages for review."""
    with closing(registry.connect()) as db:
        db.execute("BEGIN")
        return _plan(db, registry, peer, replacement, mode)[:2]


def commit(registry, peer, replacement, mode, *, owner_signature, enrollment_signature,
           witness_signature, replacement_signature):
    """Recompute under lock. Never release a quarantine as part of rollover."""
    with closing(registry.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        msg, approval, old, recovery, reason = _plan(db, registry, peer, replacement, mode)
        verify(registry.owner, owner_signature, msg)
        verify(registry.owner, enrollment_signature, approval)
        verify(recovery if reason else old, witness_signature, b"witness/" + msg)
        verify(replacement, replacement_signature, b"replacement/" + msg)
        db.execute("INSERT INTO cr5_retired VALUES(?)", (old,))
        if db.execute("""UPDATE peers SET pub=?, approval=?
                         WHERE peer=? AND pub=? AND revoked=0 AND scope='observe'""",
                      (replacement, enrollment_signature, peer, old)).rowcount != 1:
            raise ValueError("stale peer")
        registry._rotate(db, peer, reason)
