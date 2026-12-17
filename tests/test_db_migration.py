from __future__ import annotations

import sqlite3

from timeboxd.db import Database


OLD_SCHEMA = """
CREATE TABLE kids (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    balance_seconds INTEGER NOT NULL DEFAULT 0 CHECK (balance_seconds >= 0),
    created_at INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    kid_id TEXT NOT NULL REFERENCES kids(id),
    client_id TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    last_heartbeat_at INTEGER NOT NULL,
    ended_at INTEGER,
    charged_seconds INTEGER NOT NULL DEFAULT 0,
    allowance_seconds INTEGER NOT NULL DEFAULT 0,
    close_reason TEXT,
    world_name TEXT
);
INSERT INTO kids (id, display_name, balance_seconds, created_at)
VALUES ('kid1', 'Kid One', 0, 1000);
INSERT INTO sessions
(id, kid_id, client_id, started_at, last_heartbeat_at, charged_seconds, allowance_seconds)
VALUES ('s1', 'kid1', 'c1', 1000, 1000, 0, 600);
"""


def test_existing_database_gets_time_mode_columns_and_setting(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(OLD_SCHEMA)
    conn.close()

    database = Database(str(path))
    database.initialize()
    try:
        with database.read() as conn:
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(sessions)")
            }
            assert "time_mode" in columns
            assert "last_reported_elapsed_seconds" in columns
            session = conn.execute(
                "SELECT time_mode, last_reported_elapsed_seconds FROM sessions "
                "WHERE id = 's1'"
            ).fetchone()
            assert session["time_mode"] == "real"
            assert session["last_reported_elapsed_seconds"] == 0
            setting = conn.execute(
                "SELECT time_mode FROM play_settings WHERE id = 1"
            ).fetchone()
            assert setting["time_mode"] == "real"
    finally:
        database.close()
