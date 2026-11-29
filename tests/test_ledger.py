from timeboxd.ledger import adjust, charge_usage, credit, get_balance, verify_balances


def test_credit_and_idempotency(db, kid_id):
    with db.transaction() as conn:
        ledger_id, balance = credit(conn, kid_id, 600, "test", "key-1", 1000)
        assert balance == 600
        again_id, again_balance = credit(conn, kid_id, 600, "test", "key-1", 1001)
        assert again_id == ledger_id
        assert again_balance == 600
        assert conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0] == 1


def test_adjustment_clamps_at_zero(db, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 300, "test", "key-1", 1000)
        _, balance = adjust(conn, kid_id, -600, "fix", "key-2", 1001)
        assert balance == 0
        row = conn.execute(
            "SELECT delta_seconds FROM ledger WHERE idempotency_key='key-2'"
        ).fetchone()
        assert row["delta_seconds"] == -300


def test_charge_uses_available_balance(db, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 100, "test", "key-1", 1000)
        assert charge_usage(conn, kid_id, 150, None, 1001) == 100
        assert get_balance(conn, kid_id) == 0


def test_verify_balances_rebuilds_cache(db, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        conn.execute("UPDATE kids SET balance_seconds = 0 WHERE id = ?", (kid_id,))
    with db.transaction() as conn:
        assert verify_balances(conn) == [kid_id]
        assert get_balance(conn, kid_id) == 600
