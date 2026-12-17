import pytest

from timeboxd.errors import ApiError
from timeboxd.ledger import credit, get_balance
from timeboxd.sessions import (
    end_session,
    heartbeat_session,
    start_session,
)


def test_start_creates_session_and_returns_balance(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        assert started.remaining_seconds == 600
        assert started.heartbeat_seconds == 30
        assert started.time_mode == "real"
        row = conn.execute(
            "SELECT client_id, close_reason, time_mode FROM sessions"
        ).fetchone()
        assert row["client_id"] == "client-a"
        assert row["close_reason"] is None
        assert row["time_mode"] == "real"


def test_start_unknown_player_returns_403(db, settings):
    with db.transaction() as conn:
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "nobody", "client-a", None, 1000)
        assert exc.value.status_code == 403
        assert exc.value.code == "unknown_player"


def test_start_inactive_player_returns_403(db, settings, kid_id):
    with db.transaction() as conn:
        conn.execute("UPDATE kids SET active = 0 WHERE id = ?", (kid_id,))
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert exc.value.status_code == 403
        assert exc.value.code == "inactive_player"


def test_start_no_time_returns_403(db, settings, kid_id):
    with db.transaction() as conn:
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert exc.value.code == "no_time"


def test_start_same_client_replaces(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        first = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        second = start_session(conn, settings, "kid1", "client-a", "world-b", 1030)
        assert second.session_id != first.session_id
        row = conn.execute(
            "SELECT close_reason FROM sessions WHERE id=?", (first.session_id,)
        ).fetchone()
        assert row["close_reason"] == "replaced"


def test_start_different_live_client_returns_409(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "kid1", "client-b", "world-b", 1030)
        assert exc.value.status_code == 409
        assert exc.value.code == "already_playing"


def test_start_different_stale_client_replaces(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        first = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        second = start_session(conn, settings, "kid1", "client-b", "world-b", 1091)
        assert second.session_id != first.session_id
        row = conn.execute(
            "SELECT close_reason FROM sessions WHERE id=?", (first.session_id,)
        ).fetchone()
        assert row["close_reason"] == "stale"


def test_heartbeat_charges_elapsed_and_stops_at_zero(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 60, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        result = heartbeat_session(conn, settings, started.session_id, "kid1", 1061)
        assert result.remaining_seconds == 0
        assert result.stop is True
        assert get_balance(conn, kid_id) == 0


def test_heartbeat_closed_returns_410_with_close_reason(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        end_session(conn, settings, started.session_id, "kid1", None, 1010)
        with pytest.raises(ApiError) as exc:
            heartbeat_session(conn, settings, started.session_id, "kid1", 1020)
        assert exc.value.status_code == 410
        assert exc.value.code == "session_closed"
        assert exc.value.extra == {"close_reason": "ended"}


def test_end_charges_final_elapsed(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        result = end_session(conn, settings, started.session_id, "kid1", None, 1060)
        assert result.charged_seconds == 60
        assert result.remaining_seconds == 540
        assert get_balance(conn, kid_id) == 540


def test_credit_during_session_extends_allowance(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 60, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        credit(conn, kid_id, 60, "parent", "key-2", 1010)
        first = heartbeat_session(conn, settings, started.session_id, "kid1", 1060)
        assert first.remaining_seconds == 60
        assert first.stop is False
        second = heartbeat_session(conn, settings, started.session_id, "kid1", 1120)
        assert second.remaining_seconds == 0
        assert second.stop is True


def test_real_mode_heartbeat_ignores_client_reported_elapsed(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        result = heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1030,
            reported_elapsed_seconds=300,
        )
        assert result.remaining_seconds == 570
        assert result.time_mode == "real"
        assert get_balance(conn, kid_id) == 570


def test_game_mode_heartbeat_charges_reported_elapsed_not_wall_clock(
    db, settings, kid_id
):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "UPDATE play_settings SET time_mode = 'game' WHERE id = 1"
        )
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert started.time_mode == "game"
        first = heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1300,
            reported_elapsed_seconds=30,
        )
        assert first.remaining_seconds == 570
        assert first.time_mode == "game"
        second = heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1600,
            reported_elapsed_seconds=120,
        )
        assert second.remaining_seconds == 480
        assert get_balance(conn, kid_id) == 480


def test_game_mode_end_charges_reported_elapsed(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "UPDATE play_settings SET time_mode = 'game' WHERE id = 1"
        )
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1030,
            reported_elapsed_seconds=30,
        )
        ended = end_session(
            conn, settings, started.session_id, "kid1", 50, 1500
        )
        assert ended.charged_seconds == 50
        assert ended.remaining_seconds == 550
        assert get_balance(conn, kid_id) == 550


def test_game_mode_reaper_does_not_charge_wall_clock_grace(db, settings, kid_id):
    from timeboxd.sessions import reap_stale_sessions

    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "UPDATE play_settings SET time_mode = 'game' WHERE id = 1"
        )
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1030,
            reported_elapsed_seconds=30,
        )
        assert reap_stale_sessions(conn, settings, 1121) == 1
        row = conn.execute(
            "SELECT close_reason, charged_seconds FROM sessions WHERE id=?",
            (started.session_id,),
        ).fetchone()
        assert row["close_reason"] == "stale"
        assert row["charged_seconds"] == 30
        settled = end_session(
            conn, settings, started.session_id, "kid1", 70, 1200
        )
        assert settled.charged_seconds == 70
        assert get_balance(conn, kid_id) == 530


def test_game_mode_heartbeat_without_report_falls_back_to_wall_time(
    db, settings, kid_id
):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "UPDATE play_settings SET time_mode = 'game' WHERE id = 1"
        )
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        first = heartbeat_session(
            conn, settings, started.session_id, "kid1", 1030
        )
        assert first.remaining_seconds == 570
        second = heartbeat_session(
            conn,
            settings,
            started.session_id,
            "kid1",
            1060,
            reported_elapsed_seconds=60,
        )
        assert second.remaining_seconds == 540
        assert get_balance(conn, kid_id) == 540


def test_real_mode_late_end_caps_report_to_wall_time(db, settings, kid_id):
    from timeboxd.sessions import reap_stale_sessions

    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        reap_stale_sessions(conn, settings, 1091)
        result = end_session(conn, settings, started.session_id, "kid1", 300, 1200)
        assert result.charged_seconds == 200
        assert get_balance(conn, kid_id) == 400


def test_end_works_for_inactive_kid(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        conn.execute("UPDATE kids SET active = 0 WHERE id = ?", (kid_id,))
        result = end_session(conn, settings, started.session_id, "kid1", None, 1060)
        assert result.charged_seconds == 60
        assert result.remaining_seconds == 540


def test_start_device_maps_singleplayer(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "INSERT INTO kid_devices (kid_id, device_id, created_at) "
            "VALUES (?, ?, ?)",
            (kid_id, "kuba-pc", 1000),
        )
        started = start_session(
            conn,
            settings,
            "singleplayer",
            "singleplayer",
            "world-a",
            1000,
            device_id="kuba-pc",
        )
        row = conn.execute(
            "SELECT kid_id FROM sessions WHERE id = ?", (started.session_id,)
        ).fetchone()
        assert row["kid_id"] == kid_id


def test_device_takes_precedence_over_name(db, settings, kid_id):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kids (id, display_name, balance_seconds, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("kid2", "Kid Two", 0, 1000),
        )
        conn.execute(
            "INSERT INTO kid_names (kid_id, luanti_name, created_at) "
            "VALUES (?, ?, ?)",
            ("kid2", "singleplayer", 1000),
        )
        conn.execute(
            "INSERT INTO kid_devices (kid_id, device_id, created_at) "
            "VALUES (?, ?, ?)",
            (kid_id, "kuba-pc", 1000),
        )
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(
            conn,
            settings,
            "singleplayer",
            "c1",
            None,
            1000,
            device_id="kuba-pc",
        )
        row = conn.execute(
            "SELECT kid_id FROM sessions WHERE id = ?", (started.session_id,)
        ).fetchone()
        assert row["kid_id"] == kid_id


def test_device_inactive_does_not_fallback_to_name(db, settings, kid_id):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kids (id, display_name, balance_seconds, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("kid2", "Kid Two", 0, 1000),
        )
        conn.execute(
            "INSERT INTO kid_names (kid_id, luanti_name, created_at) "
            "VALUES (?, ?, ?)",
            ("kid2", "singleplayer", 1000),
        )
        conn.execute(
            "INSERT INTO kid_devices (kid_id, device_id, created_at) "
            "VALUES (?, ?, ?)",
            (kid_id, "kuba-pc", 1000),
        )
        conn.execute("UPDATE kids SET active = 0 WHERE id = ?", (kid_id,))
        credit(conn, "kid2", 600, "test", "key-1", 1000)
        with pytest.raises(ApiError) as exc:
            start_session(
                conn,
                settings,
                "singleplayer",
                "c1",
                None,
                1000,
                device_id="kuba-pc",
            )
        assert exc.value.status_code == 403
        assert exc.value.code == "inactive_player"


def test_heartbeat_and_end_use_device_identity(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute(
            "INSERT INTO kid_devices (kid_id, device_id, created_at) "
            "VALUES (?, ?, ?)",
            (kid_id, "kuba-pc", 1000),
        )
        started = start_session(
            conn,
            settings,
            "singleplayer",
            "c1",
            None,
            1000,
            device_id="kuba-pc",
        )
        heartbeat = heartbeat_session(
            conn,
            settings,
            started.session_id,
            "singleplayer",
            1030,
            device_id="kuba-pc",
        )
        assert heartbeat.remaining_seconds == 570
        ended = end_session(
            conn,
            settings,
            started.session_id,
            "singleplayer",
            None,
            1060,
            device_id="kuba-pc",
        )
        assert ended.charged_seconds == 60
        assert get_balance(conn, kid_id) == 540

