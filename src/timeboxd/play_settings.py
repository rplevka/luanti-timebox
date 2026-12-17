from __future__ import annotations

import sqlite3

TIME_MODES = ("real", "game")


def valid_time_mode(value: str) -> bool:
    return value in TIME_MODES


def get_time_mode(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT time_mode FROM play_settings WHERE id = 1"
    ).fetchone()
    if row is None or row["time_mode"] not in TIME_MODES:
        return "real"
    return str(row["time_mode"])


def set_time_mode(conn: sqlite3.Connection, mode: str, now: int) -> str:
    if not valid_time_mode(mode):
        raise ValueError(f"invalid time mode: {mode}")
    conn.execute(
        "INSERT INTO play_settings (id, time_mode, updated_at) VALUES (1, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET time_mode = excluded.time_mode, "
        "updated_at = excluded.updated_at",
        (mode, now),
    )
    return mode
