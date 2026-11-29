from timeboxd.ledger import credit, get_balance
from timeboxd.sessions import (
    end_session,
    reap_stale_sessions,
    start_session,
)


def test_reaper_charges_grace_and_closes_stale(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert reap_stale_sessions(conn, settings, 1091) == 1
        row = conn.execute(
            "SELECT close_reason, charged_seconds FROM sessions WHERE id=?",
            (started.session_id,),
        ).fetchone()
        assert row["close_reason"] == "stale"
        assert row["charged_seconds"] == 30


def test_late_end_stale_charges_reported_elapsed(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        reap_stale_sessions(conn, settings, 1091)
        result = end_session(conn, settings, started.session_id, "kid1", 300, 1200)
        assert result.charged_seconds == 300
        assert get_balance(conn, kid_id) == 300


def test_late_end_replaced_capped_at_ended_at(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        first = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        start_session(conn, settings, "kid1", "client-a", "world-b", 1030)
        result = end_session(conn, settings, first.session_id, "kid1", 300, 1200)
        assert result.charged_seconds == 30
        assert get_balance(conn, kid_id) == 570


def test_late_end_without_report_only_grace(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        reap_stale_sessions(conn, settings, 1091)
        result = end_session(conn, settings, started.session_id, "kid1", None, 1200)
        assert result.charged_seconds == 30
        assert get_balance(conn, kid_id) == 570


def test_late_end_is_idempotent(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        reap_stale_sessions(conn, settings, 1091)
        first = end_session(conn, settings, started.session_id, "kid1", 300, 1200)
        second = end_session(conn, settings, started.session_id, "kid1", 300, 1300)
        assert second.charged_seconds == first.charged_seconds
        assert get_balance(conn, kid_id) == 300


def test_settlement_window_expiry_does_not_charge(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        reap_stale_sessions(conn, settings, 1091)
        result = end_session(
            conn, settings, started.session_id, "kid1", 300, 1091 + 86401
        )
        assert result.charged_seconds == 30
        assert get_balance(conn, kid_id) == 570
