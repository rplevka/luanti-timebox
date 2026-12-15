from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, Depends, Query, Request

from ..auth import require_admin_token, require_user
from ..errors import ApiError
from ..schemas import (
    AddDeviceRequest,
    AddNameRequest,
    CreateKidRequest,
    UpdateKidRequest,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])

KID_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _validate_kid_id(kid_id: str) -> None:
    if not KID_ID_RE.fullmatch(kid_id):
        raise ApiError(422, "validation_error")


def _validate_name(name: str) -> None:
    if not name or len(name) > 64 or any(char.isspace() for char in name):
        raise ApiError(422, "validation_error")


def _validate_device_id(device_id: str) -> None:
    if not DEVICE_ID_RE.fullmatch(device_id):
        raise ApiError(422, "validation_error")


def _get_kid(conn: sqlite3.Connection, kid_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM kids WHERE id = ?", (kid_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found")
    return row


def _kid_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    names = conn.execute(
        "SELECT luanti_name, created_at FROM kid_names "
        "WHERE kid_id = ? ORDER BY created_at, luanti_name",
        (row["id"],),
    ).fetchall()
    devices = conn.execute(
        "SELECT device_id, created_at FROM kid_devices "
        "WHERE kid_id = ? ORDER BY created_at, device_id",
        (row["id"],),
    ).fetchall()
    return {
        "id": row["id"],
        "display_name": row["display_name"],
        "balance_seconds": int(row["balance_seconds"]),
        "active": bool(row["active"]),
        "names": [dict(name) for name in names],
        "devices": [dict(device) for device in devices],
    }


def _add_name(conn: sqlite3.Connection, kid_id: str, name: str, now: int) -> None:
    _validate_name(name)
    if conn.execute(
        "SELECT 1 FROM kid_names WHERE luanti_name = ?", (name,)
    ).fetchone():
        raise ApiError(409, "name_exists")
    conn.execute(
        "INSERT INTO kid_names (kid_id, luanti_name, created_at) VALUES (?, ?, ?)",
        (kid_id, name, now),
    )


def _add_device(
    conn: sqlite3.Connection, kid_id: str, device_id: str, now: int
) -> None:
    _validate_device_id(device_id)
    if conn.execute(
        "SELECT 1 FROM kid_devices WHERE device_id = ?", (device_id,)
    ).fetchone():
        raise ApiError(409, "device_exists")
    conn.execute(
        "INSERT INTO kid_devices (kid_id, device_id, created_at) "
        "VALUES (?, ?, ?)",
        (kid_id, device_id, now),
    )


@router.get("/kids")
def list_kids(
    request: Request, _: None = Depends(require_user)
) -> list[dict]:
    with request.app.state.db.read() as conn:
        rows = conn.execute("SELECT * FROM kids ORDER BY created_at, id").fetchall()
        return [_kid_json(conn, row) for row in rows]


@router.post("/kids", status_code=201)
def create_kid(
    body: CreateKidRequest,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(body.id)
    display_name = body.display_name.strip()
    if not display_name:
        raise ApiError(422, "validation_error")
    now = request.app.state.clock()
    with request.app.state.db.transaction() as conn:
        try:
            conn.execute(
                "INSERT INTO kids (id, display_name, balance_seconds, created_at) "
                "VALUES (?, ?, 0, ?)",
                (body.id, display_name, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(409, "kid_exists") from exc
        if body.luanti_name:
            _add_name(conn, body.id, body.luanti_name, now)
        row = _get_kid(conn, body.id)
        return _kid_json(conn, row)


@router.patch("/kids/{kid_id}")
def update_kid(
    kid_id: str,
    body: UpdateKidRequest,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(kid_id)
    with request.app.state.db.transaction() as conn:
        _get_kid(conn, kid_id)
        if body.display_name is not None:
            display_name = body.display_name.strip()
            if not display_name:
                raise ApiError(422, "validation_error")
            conn.execute(
                "UPDATE kids SET display_name = ? WHERE id = ?",
                (display_name, kid_id),
            )
        if body.active is not None:
            conn.execute(
                "UPDATE kids SET active = ? WHERE id = ?",
                (1 if body.active else 0, kid_id),
            )
        row = _get_kid(conn, kid_id)
        return _kid_json(conn, row)


@router.post("/kids/{kid_id}/names")
def add_name(
    kid_id: str,
    body: AddNameRequest,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(kid_id)
    now = request.app.state.clock()
    with request.app.state.db.transaction() as conn:
        _get_kid(conn, kid_id)
        _add_name(conn, kid_id, body.luanti_name, now)
        row = _get_kid(conn, kid_id)
        return _kid_json(conn, row)


@router.delete("/kids/{kid_id}/names/{luanti_name}")
def remove_name(
    kid_id: str,
    luanti_name: str,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(kid_id)
    with request.app.state.db.transaction() as conn:
        _get_kid(conn, kid_id)
        cursor = conn.execute(
            "DELETE FROM kid_names WHERE kid_id = ? AND luanti_name = ?",
            (kid_id, luanti_name),
        )
        if cursor.rowcount == 0:
            raise ApiError(404, "not_found")
    return {"deleted": True}


@router.post("/kids/{kid_id}/devices")
def add_device(
    kid_id: str,
    body: AddDeviceRequest,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(kid_id)
    now = request.app.state.clock()
    with request.app.state.db.transaction() as conn:
        _get_kid(conn, kid_id)
        _add_device(conn, kid_id, body.device_id, now)
        row = _get_kid(conn, kid_id)
        return _kid_json(conn, row)


@router.delete("/kids/{kid_id}/devices/{device_id}")
def remove_device(
    kid_id: str,
    device_id: str,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    _validate_kid_id(kid_id)
    with request.app.state.db.transaction() as conn:
        _get_kid(conn, kid_id)
        cursor = conn.execute(
            "DELETE FROM kid_devices WHERE kid_id = ? AND device_id = ?",
            (kid_id, device_id),
        )
        if cursor.rowcount == 0:
            raise ApiError(404, "not_found")
    return {"deleted": True}


@router.get("/kids/{kid_id}/ledger")
def get_ledger(
    kid_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    _: None = Depends(require_user),
) -> list[dict]:
    _validate_kid_id(kid_id)
    with request.app.state.db.read() as conn:
        _get_kid(conn, kid_id)
        rows = conn.execute(
            "SELECT id, kid_id, delta_seconds, kind, reason, session_id, "
            "idempotency_key, created_at FROM ledger WHERE kid_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (kid_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]


@router.get("/sessions")
def get_sessions(
    request: Request,
    active: bool = Query(default=False),
    _: None = Depends(require_user),
) -> list[dict]:
    query = "SELECT * FROM sessions"
    params: tuple = ()
    if active:
        query += " WHERE ended_at IS NULL"
    query += " ORDER BY started_at DESC"
    with request.app.state.db.read() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


@router.get("/health")
def health(_: None = Depends(require_admin_token)) -> dict:
    return {"status": "ok"}
