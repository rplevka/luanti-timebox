from __future__ import annotations

import pytest

from timeboxd.config import Settings
from timeboxd.db import Database


class FakeClock:
    def __init__(self, now: int = 1000) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += seconds


@pytest.fixture
def db() -> Database:
    database = Database(":memory:")
    database.initialize()
    yield database
    database.close()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        db_path=":memory:",
        admin_token="admin",
        mod_token="mod",
        credit_token="credit",
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def kid_id(db: Database) -> str:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kids (id, display_name, balance_seconds, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("kid1", "Kid One", 0, 1000),
        )
        conn.execute(
            "INSERT INTO kid_names (kid_id, luanti_name, created_at) VALUES (?, ?, ?)",
            ("kid1", "kid1", 1000),
        )
    return "kid1"
