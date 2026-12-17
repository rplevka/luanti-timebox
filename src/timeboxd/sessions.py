from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass

from .config import Settings
from .errors import ApiError
from .ledger import charge_usage, get_balance
from .play_settings import get_time_mode


@dataclass(frozen=True)
class StartResult:
    session_id: str
    remaining_seconds: int
    heartbeat_seconds: int
    time_mode: str = "real"


@dataclass(frozen=True)
class HeartbeatResult:
    remaining_seconds: int
    stop: bool
    time_mode: str = "real"


@dataclass(frozen=True)
class EndResult:
    remaining_seconds: int
    charged_seconds: int


def _session_time_mode(session: sqlite3.Row) -> str:
    try:
        mode = session["time_mode"]
    except (IndexError, KeyError):
        return "real"
    return "game" if mode == "game" else "real"


def _game_mode_elapsed(
    session: sqlite3.Row,
    reported_elapsed_seconds: int | None,
    now: int,
) -> tuple[int, int]:
    last_reported = int(session["last_reported_elapsed_seconds"])
    if reported_elapsed_seconds is None:
        elapsed = max(0, now - int(session["last_heartbeat_at"]))
        return elapsed, last_reported + elapsed
    reported = max(0, int(reported_elapsed_seconds))
    elapsed = max(0, reported - last_reported)
    return elapsed, max(last_reported, reported)


def _resolve_kid(
    conn: sqlite3.Connection,
    luanti_name: str,
    device_id: str | None = None,
    require_active: bool = True,
) -> str:
    row = None
    if device_id:
        row = conn.execute(
            "SELECT k.id, k.active FROM kid_devices d "
            "JOIN kids k ON k.id = d.kid_id WHERE d.device_id = ?",
            (device_id,),
        ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT k.id, k.active FROM kid_names n "
            "JOIN kids k ON k.id = n.kid_id WHERE n.luanti_name = ?",
            (luanti_name,),
        ).fetchone()
    if row is None:
        raise ApiError(403, "unknown_player")
    if require_active and not int(row["active"]):
        raise ApiError(403, "inactive_player")
    return str(row["id"])


def _active_session(conn: sqlite3.Connection, kid_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM sessions WHERE kid_id = ? AND ended_at IS NULL", (kid_id,)
    ).fetchone()


def _close_session(
    conn: sqlite3.Connection,
    settings: Settings,
    session: sqlite3.Row,
    now: int,
    reason: str,
) -> None:
    elapsed = max(0, now - int(session["last_heartbeat_at"]))
    if _session_time_mode(session) == "game":
        grace = 0
    else:
        grace = min(elapsed, settings.reaper_grace_seconds)
    charged = charge_usage(conn, session["kid_id"], grace, session["id"], now)
    conn.execute(
        "UPDATE sessions SET ended_at = ?, close_reason = ?, "
        "charged_seconds = charged_seconds + ? WHERE id = ?",
        (now, reason, charged, session["id"]),
    )


def start_session(
    conn: sqlite3.Connection,
    settings: Settings,
    luanti_name: str,
    client_id: str,
    world_name: str | None,
    now: int,
    device_id: str | None = None,
) -> StartResult:
    kid_id = _resolve_kid(conn, luanti_name, device_id)
    active = _active_session(conn, kid_id)
    if active is not None:
        if active["client_id"] == client_id:
            _close_session(conn, settings, active, now, "replaced")
        elif now - int(active["last_heartbeat_at"]) < settings.stale_after_seconds:
            raise ApiError(409, "already_playing")
        else:
            _close_session(conn, settings, active, now, "stale")

    balance = get_balance(conn, kid_id)
    if balance <= 0:
        raise ApiError(403, "no_time")

    session_id = uuid.uuid4().hex
    time_mode = get_time_mode(conn)
    conn.execute(
        "INSERT INTO sessions "
        "(id, kid_id, client_id, started_at, last_heartbeat_at, "
        "charged_seconds, allowance_seconds, world_name, time_mode) "
        "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
        (
            session_id,
            kid_id,
            client_id,
            now,
            now,
            balance,
            world_name,
            time_mode,
        ),
    )
    return StartResult(
        session_id, balance, settings.heartbeat_seconds, time_mode
    )


def heartbeat_session(
    conn: sqlite3.Connection,
    settings: Settings,
    session_id: str,
    luanti_name: str,
    now: int,
    device_id: str | None = None,
    reported_elapsed_seconds: int | None = None,
) -> HeartbeatResult:
    session = conn.execute(
        "SELECT * FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if session is None:
        raise ApiError(404, "not_found")
    kid_id = _resolve_kid(conn, luanti_name, device_id)
    if session["kid_id"] != kid_id:
        raise ApiError(403, "unknown_player")
    if session["ended_at"] is not None:
        raise ApiError(
            410, "session_closed", close_reason=session["close_reason"]
        )

    time_mode = _session_time_mode(session)
    balance = get_balance(conn, kid_id)
    if time_mode == "game":
        elapsed, last_reported = _game_mode_elapsed(
            session, reported_elapsed_seconds, now
        )
    else:
        elapsed = max(0, now - int(session["last_heartbeat_at"]))
        last_reported = int(session["last_reported_elapsed_seconds"])
    charged = charge_usage(conn, kid_id, min(elapsed, balance), session_id, now)
    remaining = balance - charged
    new_charged = int(session["charged_seconds"]) + charged
    new_allowance = max(
        int(session["allowance_seconds"]), new_charged + remaining
    )
    conn.execute(
        "UPDATE sessions SET last_heartbeat_at = ?, charged_seconds = ?, "
        "allowance_seconds = ?, last_reported_elapsed_seconds = ? WHERE id = ?",
        (now, new_charged, new_allowance, last_reported, session_id),
    )
    return HeartbeatResult(remaining, remaining <= 0, time_mode)


def settle_closed_session(
    conn: sqlite3.Connection,
    settings: Settings,
    session: sqlite3.Row,
    reported_elapsed_seconds: int | None,
    now: int,
) -> EndResult:
    balance = get_balance(conn, session["kid_id"])
    charged_so_far = int(session["charged_seconds"])
    ended_at = session["ended_at"]
    if reported_elapsed_seconds is None or ended_at is None:
        return EndResult(balance, charged_so_far)
    if now - int(ended_at) > settings.settlement_window_seconds:
        return EndResult(balance, charged_so_far)

    reported = max(0, int(reported_elapsed_seconds))
    last_reported = int(session["last_reported_elapsed_seconds"])
    if reported <= last_reported:
        return EndResult(balance, charged_so_far)
    allowance = int(session["allowance_seconds"])
    close_reason = session["close_reason"]
    mode = _session_time_mode(session)
    if mode == "game":
        if close_reason == "stale":
            target = min(reported, allowance)
        elif close_reason == "replaced":
            target = min(reported, allowance)
        else:
            return EndResult(balance, charged_so_far)
    elif close_reason == "stale":
        wall_elapsed = max(0, now - int(session["started_at"]))
        target = min(reported, wall_elapsed, allowance)
    elif close_reason == "replaced":
        target = min(reported, int(ended_at) - int(session["started_at"]), allowance)
    else:
        return EndResult(balance, charged_so_far)

    unbilled = max(0, target - charged_so_far)
    charged = charge_usage(conn, session["kid_id"], unbilled, session["id"], now)
    new_charged = charged_so_far + charged
    conn.execute(
        "UPDATE sessions SET charged_seconds = ?, "
        "last_reported_elapsed_seconds = ? WHERE id = ?",
        (new_charged, reported, session["id"]),
    )
    return EndResult(get_balance(conn, session["kid_id"]), new_charged)


def _settle_closed_session(
    conn: sqlite3.Connection,
    settings: Settings,
    session: sqlite3.Row,
    reported_elapsed_seconds: int | None,
    now: int,
) -> EndResult:
    return settle_closed_session(
        conn, settings, session, reported_elapsed_seconds, now
    )


def reap_stale_sessions(
    conn: sqlite3.Connection, settings: Settings, now: int
) -> int:
    rows = conn.execute(
        "SELECT * FROM sessions WHERE ended_at IS NULL AND last_heartbeat_at < ?",
        (now - settings.stale_after_seconds,),
    ).fetchall()
    for session in rows:
        _close_session(conn, settings, session, now, "stale")
    return len(rows)


def end_session(
    conn: sqlite3.Connection,
    settings: Settings,
    session_id: str,
    luanti_name: str,
    reported_elapsed_seconds: int | None,
    now: int,
    device_id: str | None = None,
) -> EndResult:
    session = conn.execute(
        "SELECT * FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if session is None:
        raise ApiError(404, "not_found")
    kid_id = _resolve_kid(
        conn, luanti_name, device_id, require_active=False
    )
    if session["kid_id"] != kid_id:
        raise ApiError(403, "unknown_player")
    if session["ended_at"] is not None:
        return _settle_closed_session(
            conn, settings, session, reported_elapsed_seconds, now
        )

    balance = get_balance(conn, kid_id)
    time_mode = _session_time_mode(session)
    if time_mode == "game":
        elapsed, last_reported = _game_mode_elapsed(
            session, reported_elapsed_seconds, now
        )
    else:
        elapsed = max(0, now - int(session["last_heartbeat_at"]))
        last_reported = int(session["last_reported_elapsed_seconds"])
    charged = charge_usage(conn, kid_id, min(elapsed, balance), session_id, now)
    remaining = balance - charged
    new_charged = int(session["charged_seconds"]) + charged
    conn.execute(
        "UPDATE sessions SET ended_at = ?, close_reason = 'ended', "
        "last_heartbeat_at = ?, charged_seconds = ?, "
        "last_reported_elapsed_seconds = ? WHERE id = ?",
        (now, now, new_charged, last_reported, session_id),
    )
    return EndResult(remaining, new_charged)
