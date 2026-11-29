from __future__ import annotations

import sqlite3


def _require_kid(conn: sqlite3.Connection, kid_id: str) -> int:
    row = conn.execute(
        "SELECT balance_seconds FROM kids WHERE id = ?", (kid_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown kid: {kid_id}")
    return int(row["balance_seconds"])


def get_balance(conn: sqlite3.Connection, kid_id: str) -> int:
    return _require_kid(conn, kid_id)


def _apply_delta(
    conn: sqlite3.Connection,
    kid_id: str,
    delta_seconds: int,
    kind: str,
    reason: str | None,
    session_id: str | None,
    idempotency_key: str | None,
    now: int,
) -> tuple[int, int]:
    balance = _require_kid(conn, kid_id)
    new_balance = max(0, balance + delta_seconds)
    actual_delta = new_balance - balance
    cursor = conn.execute(
        "INSERT INTO ledger "
        "(kid_id, delta_seconds, kind, reason, session_id, idempotency_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kid_id, actual_delta, kind, reason, session_id, idempotency_key, now),
    )
    conn.execute(
        "UPDATE kids SET balance_seconds = ? WHERE id = ?", (new_balance, kid_id)
    )
    return int(cursor.lastrowid), new_balance


def _idempotent_result(
    conn: sqlite3.Connection, kid_id: str, idempotency_key: str
) -> tuple[int, int] | None:
    row = conn.execute(
        "SELECT id FROM ledger WHERE kid_id = ? AND idempotency_key = ?",
        (kid_id, idempotency_key),
    ).fetchone()
    if row is None:
        return None
    return int(row["id"]), get_balance(conn, kid_id)


def credit(
    conn: sqlite3.Connection,
    kid_id: str,
    seconds: int,
    reason: str | None,
    idempotency_key: str,
    now: int,
) -> tuple[int, int]:
    existing = _idempotent_result(conn, kid_id, idempotency_key)
    if existing is not None:
        return existing
    return _apply_delta(
        conn, kid_id, seconds, "credit", reason, None, idempotency_key, now
    )


def adjust(
    conn: sqlite3.Connection,
    kid_id: str,
    seconds: int,
    reason: str | None,
    idempotency_key: str,
    now: int,
) -> tuple[int, int]:
    existing = _idempotent_result(conn, kid_id, idempotency_key)
    if existing is not None:
        return existing
    return _apply_delta(
        conn, kid_id, seconds, "adjustment", reason, None, idempotency_key, now
    )


def charge_usage(
    conn: sqlite3.Connection,
    kid_id: str,
    seconds: int,
    session_id: str | None,
    now: int,
) -> int:
    balance = _require_kid(conn, kid_id)
    charged = min(max(0, seconds), balance)
    if charged == 0:
        return 0
    _apply_delta(conn, kid_id, -charged, "usage", None, session_id, None, now)
    return charged


def verify_balances(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT k.id, k.balance_seconds, COALESCE(SUM(l.delta_seconds), 0) AS total "
        "FROM kids k LEFT JOIN ledger l ON l.kid_id = k.id "
        "GROUP BY k.id"
    ).fetchall()
    repaired: list[str] = []
    for row in rows:
        total = int(row["total"])
        if int(row["balance_seconds"]) != total:
            conn.execute(
                "UPDATE kids SET balance_seconds = ? WHERE id = ?",
                (max(0, total), row["id"]),
            )
            repaired.append(row["id"])
    return repaired
