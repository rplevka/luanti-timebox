import pytest

from timeboxd.db import Database


def test_initialize_creates_all_tables(tmp_path):
    db = Database(str(tmp_path / "timebox.db"))
    db.initialize()
    with db.read() as conn:
        names = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"kids", "kid_names", "ledger", "sessions"} <= names
    db.close()


def test_transaction_rolls_back(tmp_path):
    db = Database(str(tmp_path / "timebox.db"))
    db.initialize()
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO kids (id, display_name, balance_seconds, created_at) "
                "VALUES ('k','K',0,0)"
            )
            raise RuntimeError("boom")
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM kids").fetchone()[0] == 0
    db.close()
