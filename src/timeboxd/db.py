from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS kids (
    id              TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    balance_seconds INTEGER NOT NULL DEFAULT 0 CHECK (balance_seconds >= 0),
    created_at      INTEGER NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS kid_names (
    kid_id          TEXT NOT NULL REFERENCES kids(id),
    luanti_name     TEXT NOT NULL UNIQUE,
    created_at      INTEGER NOT NULL,
    PRIMARY KEY (kid_id, luanti_name)
);

CREATE TABLE IF NOT EXISTS kid_devices (
    kid_id          TEXT NOT NULL REFERENCES kids(id),
    device_id       TEXT NOT NULL UNIQUE,
    created_at      INTEGER NOT NULL,
    PRIMARY KEY (kid_id, device_id)
);

CREATE TABLE IF NOT EXISTS ledger (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kid_id          TEXT NOT NULL REFERENCES kids(id),
    delta_seconds   INTEGER NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('credit', 'usage', 'adjustment')),
    reason          TEXT,
    session_id      TEXT,
    idempotency_key TEXT,
    created_at      INTEGER NOT NULL,
    UNIQUE (kid_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS sessions (
    id                TEXT PRIMARY KEY,
    kid_id            TEXT NOT NULL REFERENCES kids(id),
    client_id         TEXT NOT NULL,
    started_at        INTEGER NOT NULL,
    last_heartbeat_at INTEGER NOT NULL,
    ended_at          INTEGER,
    charged_seconds   INTEGER NOT NULL DEFAULT 0,
    allowance_seconds INTEGER NOT NULL DEFAULT 0,
    close_reason      TEXT,
    world_name        TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS one_active_session_per_kid
    ON sessions(kid_id) WHERE ended_at IS NULL;
"""


class Database:
    def __init__(self, path: str) -> None:
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    def initialize(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.rollback()
                raise
            else:
                self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
