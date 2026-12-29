# SPDX-License-Identifier: GPL-3.0-only
"""Persistent consumed-token index for executor replay protection."""

from __future__ import annotations

import fcntl
import json
import os
import threading
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import FrozenSet, Union


class TokenReplayLedger:
    """Append-only JSONL ledger of consumed capability-token identifiers."""

    def __init__(self, path: Union[str, Path]) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._pid = os.getpid()
        self._stamp = None
        # Empty filename creates a private temporary SQLite database.
        self._db = sqlite3.connect("", check_same_thread=False)
        self._db.execute("PRAGMA cache_size=-512")
        self._db.execute("CREATE TABLE used (id TEXT PRIMARY KEY) WITHOUT ROWID")
        if self.path.exists():
            with self._locked():
                pass

    def close(self):
        with self._lock:
            self._db.close()

    @contextmanager
    def _locked(self):
        if self._pid != os.getpid():
            raise RuntimeError("reopen replay ledger after fork")
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW
            if self._stamp is None:
                flags |= os.O_CREAT
            with os.fdopen(os.open(self.path, flags, 0o600), "a+", encoding="utf-8") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                stamp = _stamp(f)
                if self._stamp is not None:
                    if stamp[:2] != self._stamp[:2] or stamp[2] < self._stamp[2]:
                        raise ValueError("replay file replaced or shortened")
                if stamp != self._stamp:
                    # Revalidate after another process writes. Never trust a saved index.
                    with self._db:
                        self._db.execute("CREATE TABLE IF NOT EXISTS incoming "
                                         "(id TEXT PRIMARY KEY) WITHOUT ROWID")
                        self._db.execute("DELETE FROM incoming")
                        f.seek(0)
                        self._db.executemany("INSERT OR IGNORE INTO incoming VALUES (?)",
                                             ((key,) for key in _ids(f)))
                        missing = self._db.execute(
                            "SELECT 1 FROM used WHERE NOT EXISTS "
                            "(SELECT 1 FROM incoming WHERE incoming.id=used.id) LIMIT 1"
                        ).fetchone()
                        if missing:
                            raise ValueError("previously consumed token missing")
                        self._db.execute("DROP TABLE used")
                        self._db.execute("ALTER TABLE incoming RENAME TO used")
                    self._stamp = stamp
                yield f

    def _seen(self, key):
        return self._db.execute("SELECT 1 FROM used WHERE id=?", (key,)).fetchone() is not None

    def __contains__(self, token_id: object) -> bool:
        key = _normalize(token_id)
        if not key:
            return False
        with self._locked():
            return self._seen(key)

    def add(self, token_id: str) -> None:
        self.consume(token_id)

    def consume(self, token_id: str) -> bool:
        """Atomically consume a token across threads and local processes."""
        normalized = _normalize(token_id)
        if not normalized:
            raise ValueError("token_id must be a non-empty normalized string")

        with self._locked() as f:
            if self._seen(normalized):
                return False
            record = {"schema": "velvet.token.replay.v1", "token_id": normalized,
                      "state": "consumed"}
            size = os.fstat(f.fileno()).st_size
            prefix = "\n" if size and os.pread(f.fileno(), 1, size-1) != b"\n" else ""
            f.seek(0, os.SEEK_END)
            f.write(prefix + json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())
            if size == 0:
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            with self._db:
                self._db.execute("INSERT INTO used VALUES (?)", (normalized,))
            self._stamp = _stamp(f)
            return True

    def snapshot(self) -> FrozenSet[str]:
        with self._locked():
            return frozenset(row[0] for row in self._db.execute("SELECT id FROM used"))


def _stamp(f):
    st = os.fstat(f.fileno())
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _ids(handle):
    for line_number, line in enumerate(handle, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"token replay ledger line {line_number} is invalid JSON: {exc}"
            ) from exc
        if not isinstance(record, dict):
            raise ValueError(f"token replay ledger line {line_number} must be an object")
        if record.get("schema") != "velvet.token.replay.v1":
            raise ValueError(f"token replay ledger line {line_number} has an unsupported schema")
        if record.get("state") != "consumed":
            raise ValueError(f"token replay ledger line {line_number} has an invalid state")
        token_id = _normalize(record.get("token_id"))
        if not token_id:
            raise ValueError(f"token replay ledger line {line_number} has an invalid token_id")
        yield token_id


def _normalize(value: object) -> str:
    if not isinstance(value, str):
        return ""
    normalized = " ".join(value.strip().split()).lower()
    return normalized if normalized == value else ""
