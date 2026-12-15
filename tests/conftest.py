from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from timeboxd.app import create_app
from timeboxd.config import Settings
from timeboxd.db import Database
from timeboxd.ledger import credit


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


@pytest.fixture
def kid(db: Database, kid_id: str) -> str:
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "seed-kid", 1000)
    return kid_id


@pytest.fixture
def client(settings: Settings, db: Database, clock: FakeClock) -> TestClient:
    app = create_app(settings=settings, db=db, clock=clock, start_reaper=False, start_mqtt=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def started(client: TestClient, settings: Settings, kid: str) -> dict:
    response = client.post(
        "/v1/play/sessions",
        headers={"Authorization": f"Bearer {settings.mod_token}"},
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert response.status_code == 201
    return response.json()
