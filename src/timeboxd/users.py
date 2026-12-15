from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3

from .passwords import hash_password

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,64}$")
SESSION_TTL_SECONDS = 24 * 60 * 60


def normalize_username(value: str) -> str:
    return value.strip().lower()


def valid_username(value: str) -> bool:
    return bool(USERNAME_RE.fullmatch(value))


def valid_role(value: str) -> bool:
    return value in ("admin", "user")


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def user_payload(row: sqlite3.Row) -> dict:
    last_login = row["last_login_at"]
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "created_at": int(row["created_at"]),
        "last_login_at": int(last_login) if last_login is not None else None,
    }


def create_user(
    conn: sqlite3.Connection,
    username: str,
    display_name: str,
    password: str,
    role: str,
    now: int,
) -> sqlite3.Row:
    user_id = secrets.token_hex(16)
    password_hash = hash_password(password)
    conn.execute(
        "INSERT INTO users "
        "(id, username, display_name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, username, display_name, password_hash, role, now, now),
    )
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def user_by_username(
    conn: sqlite3.Connection, username: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, username, display_name, role, created_at, last_login_at "
        "FROM users ORDER BY username"
    ).fetchall()


def mark_user_login(conn: sqlite3.Connection, user_id: str, now: int) -> None:
    conn.execute(
        "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
        (now, now, user_id),
    )


def create_session(
    conn: sqlite3.Connection,
    user_id: str | None,
    role: str,
    label: str,
    now: int,
) -> tuple[str, int]:
    token = secrets.token_urlsafe(32)
    expires_at = now + SESSION_TTL_SECONDS
    conn.execute("DELETE FROM user_sessions WHERE expires_at <= ?", (now,))
    conn.execute(
        "INSERT INTO user_sessions "
        "(token_hash, user_id, role, label, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (token_digest(token), user_id, role, label, now, expires_at),
    )
    return token, expires_at


def session_by_token(
    conn: sqlite3.Connection, token: str, now: int
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT s.user_id, s.role, s.expires_at, u.username, u.display_name "
        "FROM user_sessions s LEFT JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (token_digest(token), now),
    ).fetchone()


def delete_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute(
        "DELETE FROM user_sessions WHERE token_hash = ?", (token_digest(token),)
    )
