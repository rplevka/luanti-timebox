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
    world_name        TEXT,
    time_mode         TEXT NOT NULL DEFAULT 'real',
    last_reported_elapsed_seconds INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS one_active_session_per_kid
    ON sessions(kid_id) WHERE ended_at IS NULL;

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    created_at    INTEGER NOT NULL,
    updated_at    INTEGER NOT NULL,
    last_login_at INTEGER
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     TEXT REFERENCES users(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    label       TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS user_sessions_expires_at_idx
    ON user_sessions(expires_at);

CREATE TABLE IF NOT EXISTS mqtt_settings (
    id                INTEGER PRIMARY KEY CHECK (id = 1),
    enabled           INTEGER NOT NULL DEFAULT 0,
    host              TEXT NOT NULL DEFAULT 'localhost',
    port              INTEGER NOT NULL DEFAULT 1883,
    username          TEXT NOT NULL DEFAULT '',
    password_ciphertext TEXT,
    tls               INTEGER NOT NULL DEFAULT 0,
    discovery_enabled INTEGER NOT NULL DEFAULT 1,
    discovery_prefix  TEXT NOT NULL DEFAULT 'homeassistant',
    base_topic        TEXT NOT NULL DEFAULT 'luanti-timebox',
    client_id         TEXT NOT NULL DEFAULT '',
    updated_at        INTEGER NOT NULL
);

INSERT OR IGNORE INTO mqtt_settings (id, updated_at) VALUES (1, 0);

CREATE TABLE IF NOT EXISTS play_settings (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    time_mode  TEXT NOT NULL DEFAULT 'real' CHECK (time_mode IN ('real', 'game')),
    updated_at INTEGER NOT NULL
);

INSERT OR IGNORE INTO play_settings (id, time_mode, updated_at)
VALUES (1, 'real', 0);
"""


class Database:
    def __init__(self, path: str) -> None:
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    def _migrate_sessions(self) -> None:
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        if "time_mode" not in columns:
            self._conn.execute(
                "ALTER TABLE sessions ADD COLUMN time_mode TEXT NOT NULL DEFAULT 'real'"
            )
        if "last_reported_elapsed_seconds" not in columns:
            self._conn.execute(
                "ALTER TABLE sessions ADD COLUMN "
                "last_reported_elapsed_seconds INTEGER NOT NULL DEFAULT 0"
            )

    def initialize(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate_sessions()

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
