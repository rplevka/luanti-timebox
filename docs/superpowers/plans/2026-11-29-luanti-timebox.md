# Luanti Timebox Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a `timebox` Luanti mod, a SQLite/FastAPI allowance service on the NAS, and a minimal parent page that grants and subtracts minutes.

**Architecture:** The mod runs inside each local Luanti world, starts a session on join, heartbeats against the NAS service, and kicks the player at zero. The service owns one ledger per child, resolves names through `kid_names`, and runs a reaper for abandoned sessions. A single static admin page calls the same JSON API.

**Tech Stack:** Python 3.12+, FastAPI, stdlib `sqlite3`, pytest/httpx, Lua 5.1-compatible mod, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-28-luanti-timebox-design.md`

## Global Constraints

- Python 3.12 or newer; use stdlib `sqlite3`, not SQLAlchemy or Postgres.
- The database is never exposed to the Luanti client. All client access is through the HTTP API.
- One active session per child, enforced by a partial unique index.
- The balance is per child. There is no world scope in `kids` or `ledger`.
- A child may have multiple Luanti names, one per game. A name belongs to exactly one child.
- Tokens are environment variables only: `ADMIN_TOKEN`, `MOD_TOKEN`, optional `CREDIT_TOKEN`. Compare with `secrets.compare_digest`.
- Reaper defaults: stale after 90 seconds, interim grace 30 seconds, run every 30 seconds, settlement window 86400 seconds.
- Error responses are JSON `{"error": "<code>"}` plus optional fields such as `close_reason`.
- The mod is installed per game. No engine patch, no fork, no custom main menu in this build.
- LAN HTTP is acceptable for v1; do not expose the service to the internet.
- All service tests must run without a real Luanti client, a real NAS, or network access.
- Commit after every task.

## Review Focus

These are the failure modes most likely to bite, with the task that pins each one:

1. A parent credits minutes while the child is playing. The next heartbeat must extend the local timer, not kick. Task 4 `test_credit_during_session_extends_allowance`, Task 6 `test_heartbeat_after_credit_extends`.
2. A child switches worlds on the same client; a second live client must not replace the first in a loop. Task 4 `test_start_same_client_replaces`, `test_start_different_live_client_returns_409`.
3. The NAS is unreachable at join versus mid-session. Join fails closed; mid-session keeps the local deadline. Task 10 manual checklist.
4. A retried credit or adjustment with the same idempotency key must not double-apply. Task 3 `test_credit_and_idempotency`, Task 7 `test_adjustment_is_idempotent`.
5. A stale close and a replaced close settle differently: stale uses the reported elapsed, replaced caps at `ended_at`. Task 5 `test_late_end_stale_charges_report`, `test_late_end_replaced_capped_at_ended_at`.

## File Structure

```text
luanti-timebox/
  pyproject.toml
  README.md
  Dockerfile
  docker-compose.yml
  .gitignore
  src/timeboxd/
    __init__.py
    config.py
    clock.py
    db.py
    errors.py
    auth.py
    ledger.py
    sessions.py
    schemas.py
    app.py
    routes/
      __init__.py
      play.py
      admin.py
      credits.py
    static/
      admin.html
  tests/
    conftest.py
    test_config.py
    test_db.py
    test_ledger.py
    test_sessions.py
    test_reaper.py
    test_auth.py
    test_play_api.py
    test_admin_api.py
    test_credits_api.py
    test_app.py
    test_install_script.py
  mod/timebox/
    mod.conf
    init.lua
    state.lua
    api.lua
    ui.lua
  tests/mod/
    stub_core.lua
    test_state.lua
    test_api.lua
    manual.md
  scripts/
    install_mod.sh
  docs/superpowers/specs/2026-11-28-luanti-timebox-design.md
  docs/superpowers/plans/2026-11-29-luanti-timebox.md
```

The project is a standalone git repository rooted at `luanti-timebox/`. Run `git init` there once if it is not already a repository.

---

### Task 1: Project Scaffold, Settings, and Clock

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `README.md`
- Create: `src/timeboxd/__init__.py`, `src/timeboxd/config.py`, `src/timeboxd/clock.py`, `src/timeboxd/errors.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Settings.from_env(env: Mapping[str, str] | None = None) -> Settings`
- Produces: `Clock = Callable[[], int]`, `utc_now() -> int`
- Produces: `ApiError(status_code: int, code: str, **extra)` with public `status_code`, `code`, `extra` attributes.
- `Settings` fields: `db_path`, `admin_token`, `mod_token`, `credit_token`, `heartbeat_seconds`, `stale_after_seconds`, `reaper_grace_seconds`, `settlement_window_seconds`, `reaper_interval_seconds`.

- [ ] **Step 1: Write the failing settings tests**

```python
def test_settings_defaults_and_required_tokens():
    s = Settings.from_env({"ADMIN_TOKEN": "admin", "MOD_TOKEN": "mod"})
    assert s.db_path == "/data/timebox.db"
    assert s.heartbeat_seconds == 30
    assert s.stale_after_seconds == 90
    assert s.reaper_grace_seconds == 30
    assert s.settlement_window_seconds == 86400
    assert s.credit_token is None
    with pytest.raises(ValueError):
        Settings.from_env({"ADMIN_TOKEN": "admin"})

def test_settings_parses_optional_values():
    s = Settings.from_env({
        "ADMIN_TOKEN": "a", "MOD_TOKEN": "m", "CREDIT_TOKEN": "c",
        "TIMEBOX_DB_PATH": "/tmp/t.db", "HEARTBEAT_SECONDS": "15",
    })
    assert s.credit_token == "c"
    assert s.db_path == "/tmp/t.db"
    assert s.heartbeat_seconds == 15
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError` or missing `Settings`.

- [ ] **Step 3: Implement the scaffold and settings**

Create `pyproject.toml` with `requires-python = ">=3.12"`, `fastapi>=0.115,<1`, `uvicorn[standard]>=0.30,<1`, dev extras `pytest>=8`, `httpx>=0.27`, and setuptools package discovery under `src`. Include `timeboxd = ["static/*.html"]` package data.

Implement `Settings.from_env` to read the exact environment variable names above, parse integers, require non-empty `ADMIN_TOKEN` and `MOD_TOKEN`, and raise `ValueError` with a specific missing name. Implement `utc_now()` as `int(time.time())`. Create `errors.py` with the `ApiError` exception; Task 6 adds the FastAPI handler.

- [ ] **Step 4: Install and run the tests**

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest tests/test_config.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .gitignore README.md src/timeboxd tests/test_config.py
git commit -m "chore: scaffold timebox service and settings"
```

---

### Task 2: SQLite Schema and Transactions

**Files:**
- Create: `src/timeboxd/db.py`
- Create: `tests/conftest.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces: `Database(path: str)`
- Produces: `Database.initialize() -> None`
- Produces: `Database.read()` context manager yielding `sqlite3.Connection`
- Produces: `Database.transaction()` context manager that runs `BEGIN IMMEDIATE`, commits on exit, rolls back on exception.
- Produces: `Database.close() -> None`

- [ ] **Step 1: Write the failing database tests**

```python
def test_initialize_creates_all_tables(tmp_path):
    db = Database(str(tmp_path / "timebox.db"))
    db.initialize()
    with db.read() as conn:
        names = {row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"kids", "kid_names", "ledger", "sessions"} <= names

def test_transaction_rolls_back(tmp_path):
    db = Database(str(tmp_path / "timebox.db"))
    db.initialize()
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO kids (id, display_name, balance_seconds, created_at) VALUES ('k','K',0,0)")
            raise RuntimeError("boom")
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM kids").fetchone()[0] == 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_db.py -v`
Expected: FAIL with `ModuleNotFoundError` for `timeboxd.db`.

- [ ] **Step 3: Implement the database module**

Copy the four-table schema exactly from spec §8. Use `sqlite3.connect(path, check_same_thread=False)`, `row_factory = sqlite3.Row`, `PRAGMA foreign_keys = ON`, and `PRAGMA journal_mode = WAL` for file paths. Guard every connection use with one `threading.RLock`. `transaction()` must issue `BEGIN IMMEDIATE` and roll back on any exception.

Create `tests/conftest.py` with four fixtures used by later tasks:
- `db`: an initialized `Database(":memory:")`.
- `settings`: `Settings(db_path=":memory:", admin_token="admin", mod_token="mod", credit_token="credit")`.
- `clock`: a mutable `FakeClock` whose `now` starts at 1000 and whose `advance(seconds)` increments it.
- `kid_id`: insert a kid `kid1` with display name "Kid One" and a `kid_names` row `kid1`, return `"kid1"`.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_db.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/db.py tests/conftest.py tests/test_db.py
git commit -m "feat: add sqlite schema and transaction helper"
```

---

### Task 3: Ledger Credits, Adjustments, and Charges

**Files:**
- Create: `src/timeboxd/ledger.py`
- Test: `tests/test_ledger.py`

**Interfaces:**
- Produces: `get_balance(conn, kid_id: str) -> int`
- Produces: `credit(conn, kid_id: str, seconds: int, reason: str | None, idempotency_key: str, now: int) -> tuple[int, int]` returning `(ledger_id, new_balance)`.
- Produces: `adjust(conn, kid_id: str, seconds: int, reason: str | None, idempotency_key: str, now: int) -> tuple[int, int]`; `seconds` may be negative.
- Produces: `charge_usage(conn, kid_id: str, seconds: int, session_id: str | None, now: int) -> int` returning the amount actually charged.
- Produces: `verify_balances(conn) -> list[str]` returning repaired kid ids.

- [ ] **Step 1: Write the failing ledger tests**

```python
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
        row = conn.execute("SELECT delta_seconds FROM ledger WHERE idempotency_key='key-2'").fetchone()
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_ledger.py -v`
Expected: FAIL with missing module.

- [ ] **Step 3: Implement the ledger**

Use one private `_apply_delta` that inserts a ledger row, updates `kids.balance_seconds` with a clamp at zero, and returns `(ledger_id, new_balance)`. `credit` and `adjust` check `(kid_id, idempotency_key)` first and return the existing row and current balance. `charge_usage` charges `min(seconds, balance)` and inserts no ledger row when the charge is zero. `verify_balances` compares each cached balance with `SUM(delta_seconds)` and repairs mismatches.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_ledger.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/ledger.py tests/test_ledger.py
git commit -m "feat: add idempotent ledger and balance accounting"
```

---

### Task 4: Session Start, Heartbeat, and End

**Files:**
- Create: `src/timeboxd/sessions.py`
- Test: `tests/test_sessions.py`

**Interfaces:**
- Produces: `StartResult(session_id: str, remaining_seconds: int, heartbeat_seconds: int)`
- Produces: `HeartbeatResult(remaining_seconds: int, stop: bool)`
- Produces: `EndResult(remaining_seconds: int, charged_seconds: int)`
- Produces: `start_session(conn, settings, luanti_name: str, client_id: str, world_name: str | None, now: int) -> StartResult`
- Produces: `heartbeat_session(conn, settings, session_id: str, luanti_name: str, now: int) -> HeartbeatResult`
- Produces: `end_session(conn, settings, session_id: str, luanti_name: str, reported_elapsed_seconds: int | None, now: int) -> EndResult`
- Consumes: `ledger.get_balance`, `ledger.charge_usage`; `errors.ApiError`.

- [ ] **Step 1: Write the failing session tests**

```python
def test_start_same_client_replaces(db, settings, kid_id, clock):
    with db.transaction() as conn:
        first = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        second = start_session(conn, settings, "kid1", "client-a", "world-b", 1030)
        assert second.session_id != first.session_id
        row = conn.execute("SELECT close_reason FROM sessions WHERE id=?", (first.session_id,)).fetchone()
        assert row["close_reason"] == "replaced"

def test_start_different_live_client_returns_409(db, settings, kid_id):
    with db.transaction() as conn:
        start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "kid1", "client-b", "world-b", 1030)
        assert exc.value.status_code == 409
        assert exc.value.code == "already_playing"

def test_start_different_stale_client_replaces(db, settings, kid_id):
    with db.transaction() as conn:
        first = start_session(conn, settings, "kid1", "client-a", "world-a", 1000)
        second = start_session(conn, settings, "kid1", "client-b", "world-b", 1091)
        assert second.session_id != first.session_id
        row = conn.execute("SELECT close_reason FROM sessions WHERE id=?", (first.session_id,)).fetchone()
        assert row["close_reason"] == "stale"

def test_start_no_time_returns_403(db, settings, kid_id):
    with db.transaction() as conn:
        with pytest.raises(ApiError) as exc:
            start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert exc.value.code == "no_time"

def test_heartbeat_charges_elapsed_and_stops_at_zero(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 60, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        result = heartbeat_session(conn, settings, started.session_id, "kid1", 1061)
        assert result.remaining_seconds == 0
        assert result.stop is True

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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_sessions.py -v`
Expected: FAIL with missing module.

- [ ] **Step 3: Implement the session functions**

Resolve `luanti_name` through `kid_names` joined to `kids`. Raise `ApiError(403, "unknown_player")` or `ApiError(403, "inactive_player")` as appropriate. `start_session` checks the active session: same `client_id` closes it with `_close_session(..., "replaced")`; a different recent client raises `409 already_playing`; a different stale client closes with `"stale"`. Then raise `no_time` if the balance is zero, otherwise insert the session with `allowance_seconds = balance`.

`heartbeat_session` verifies the session belongs to the named kid, raises `410 session_closed` with `close_reason` when `ended_at` is set, charges `min(now - last_heartbeat_at, balance)`, and updates `last_heartbeat_at`, `charged_seconds`, and `allowance_seconds = max(allowance_seconds, charged_seconds + remaining)`.

`end_session` charges the final elapsed time when the session is open and sets `ended_at`, `close_reason = "ended"`. When the session is already closed, delegate to the Task 5 settlement function.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_sessions.py -v`
Expected: PASS for start, heartbeat, and end tests.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/sessions.py tests/test_sessions.py
git commit -m "feat: add session start heartbeat and end"
```

---

### Task 5: Reaper and Late Settlement

**Files:**
- Modify: `src/timeboxd/sessions.py`
- Test: `tests/test_reaper.py`

**Interfaces:**
- Produces: `reap_stale_sessions(conn, settings, now: int) -> int`
- Produces: `settle_closed_session(conn, settings, session_row, reported_elapsed_seconds: int | None, now: int) -> EndResult`
- `_close_session(conn, settings, session_row, now, reason)` is shared by start replacement and the reaper.

- [ ] **Step 1: Write the failing reaper and settlement tests**

```python
def test_reaper_charges_grace_and_closes_stale(db, settings, kid_id):
    with db.transaction() as conn:
        credit(conn, kid_id, 600, "test", "key-1", 1000)
        started = start_session(conn, settings, "kid1", "client-a", None, 1000)
        assert reap_stale_sessions(conn, settings, 1091) == 1
        row = conn.execute("SELECT close_reason, charged_seconds FROM sessions WHERE id=?",
                           (started.session_id,)).fetchone()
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
        result = end_session(conn, settings, started.session_id, "kid1", 300, 1091 + 86401)
        assert result.charged_seconds == 30
        assert get_balance(conn, kid_id) == 570
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_reaper.py -v`
Expected: FAIL with missing `reap_stale_sessions`.

- [ ] **Step 3: Implement the reaper and settlement**

`reap_stale_sessions` selects open sessions with `last_heartbeat_at < now - stale_after_seconds` and closes each with `_close_session(..., "stale")`, which charges `min(now - last_heartbeat_at, reaper_grace_seconds)`. `settle_closed_session` returns the stored result when the session is older than the settlement window or has no report. For `stale`, target is `min(reported_elapsed_seconds, allowance_seconds)`. For `replaced`, target is `min(reported_elapsed_seconds, ended_at - started_at, allowance_seconds)`. Charge `min(target - charged_seconds, balance)` and update `charged_seconds`.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_reaper.py tests/test_sessions.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/sessions.py tests/test_reaper.py
git commit -m "feat: add stale session reaper and late settlement"
```

---

### Task 6: Errors, Auth, Schemas, and Play API

**Files:**
- Modify: `src/timeboxd/errors.py`
- Create: `src/timeboxd/auth.py`, `src/timeboxd/schemas.py`
- Create: `src/timeboxd/routes/__init__.py`, `src/timeboxd/routes/play.py`
- Create: `src/timeboxd/app.py`
- Modify: `tests/conftest.py`
- Create: `tests/test_auth.py`, `tests/test_play_api.py`

**Interfaces:**
- Produces: `ApiError(status_code: int, code: str, **extra)` and an exception handler returning `{"error": code, **extra}`.
- Produces: `require_mod_token`, `require_admin_token`, `require_credit_or_admin` FastAPI dependencies.
- Produces: `create_app(settings: Settings | None = None, db: Database | None = None, clock: Clock = utc_now, start_reaper: bool = True) -> FastAPI`.
- Produces: request models `StartSessionRequest(luanti_name, client_id, world_name=None)`, `HeartbeatRequest(luanti_name)`, `EndSessionRequest(luanti_name, reported_elapsed_seconds=None)`.

- [ ] **Step 1: Write the failing API tests**

```python
def test_start_endpoint_returns_session(client, settings, kid):
    resp = client.post("/v1/play/sessions", headers=auth(settings.mod_token), json={
        "luanti_name": "kid1", "client_id": "c1", "world_name": "w1"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["remaining_seconds"] == 600
    assert body["heartbeat_seconds"] == 30

def test_start_unknown_name_returns_403(client, settings):
    resp = client.post("/v1/play/sessions", headers=auth(settings.mod_token), json={
        "luanti_name": "nobody", "client_id": "c1"})
    assert resp.status_code == 403
    assert resp.json() == {"error": "unknown_player"}

def test_heartbeat_replaced_returns_close_reason(client, settings, started):
    client.post("/v1/play/sessions", headers=auth(settings.mod_token), json={
        "luanti_name": "kid1", "client_id": "c1"})
    resp = client.post(f"/v1/play/sessions/{started['session_id']}/heartbeat",
                       headers=auth(settings.mod_token), json={"luanti_name": "kid1"})
    assert resp.status_code == 410
    assert resp.json() == {"error": "session_closed", "close_reason": "replaced"}

def test_heartbeat_after_credit_extends(client, settings, started):
    client.post("/v1/kids/kid1/credits", headers=auth(settings.admin_token),
                json={"seconds": 60, "reason": "test", "idempotency_key": "c1"})
    resp = client.post(f"/v1/play/sessions/{started['session_id']}/heartbeat",
                       headers=auth(settings.mod_token), json={"luanti_name": "kid1"})
    assert resp.status_code == 200
    assert resp.json()["remaining_seconds"] > started["remaining_seconds"] - 30

def test_heartbeat_inactive_player_returns_403(client, settings, started):
    client.patch("/v1/admin/kids/kid1", headers=auth(settings.admin_token), json={"active": False})
    resp = client.post(f"/v1/play/sessions/{started['session_id']}/heartbeat",
                       headers=auth(settings.mod_token), json={"luanti_name": "kid1"})
    assert resp.status_code == 403
    assert resp.json() == {"error": "inactive_player"}

def test_end_unknown_session_returns_404(client, settings):
    resp = client.post("/v1/play/sessions/nope/end", headers=auth(settings.mod_token),
                       json={"luanti_name": "kid1"})
    assert resp.status_code == 404
    assert resp.json() == {"error": "not_found"}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_play_api.py -v`
Expected: FAIL with missing app/routes.

- [ ] **Step 3: Implement the plumbing and play routes**

Create the app factory with `app.state.settings`, `app.state.db`, `app.state.clock`. Extend `tests/conftest.py` with a `client` fixture using `TestClient(create_app(settings, db, clock, start_reaper=False))`, a `kid` fixture that creates `kid1`, its name, and a 600-second credit, and a `started` fixture that starts a session for `kid` with `client_id="c1"`. Implement the three play routes, calling the session functions inside `db.transaction()`. Add the `ApiError` handler. Implement bearer-token extraction and constant-time comparison.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_auth.py tests/test_play_api.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd tests/conftest.py tests/test_auth.py tests/test_play_api.py
git commit -m "feat: add play API with token auth and error handling"
```

---

### Task 7: Admin and Credit APIs

**Files:**
- Create: `src/timeboxd/routes/admin.py`, `src/timeboxd/routes/credits.py`
- Modify: `src/timeboxd/app.py`
- Test: `tests/test_admin_api.py`, `tests/test_credits_api.py`

**Interfaces:**
- Produces: admin routes from spec §9.4: kids CRUD, names add/remove, ledger, sessions, health.
- Produces: credit route `POST /v1/kids/{kid_id}/credits` with admin or credit token.
- Produces: adjustment route `POST /v1/kids/{kid_id}/adjustments` with admin token only.
- Consumes: `ledger.credit`, `ledger.adjust`, `ledger.get_balance`.

- [ ] **Step 1: Write the failing admin and credit tests**

```python
def test_create_kid_with_name_and_add_second_name(client, settings):
    r = client.post("/v1/admin/kids", headers=auth(settings.admin_token),
                    json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1_game_a"})
    assert r.status_code == 201
    r = client.post("/v1/admin/kids/kid1/names", headers=auth(settings.admin_token),
                    json={"luanti_name": "kid1_game_b"})
    assert r.status_code == 200
    r = client.get("/v1/admin/kids", headers=auth(settings.admin_token))
    kid = r.json()[0]
    assert {n["luanti_name"] for n in kid["names"]} == {"kid1_game_a", "kid1_game_b"}

def test_credit_token_can_credit_but_not_adjust(client, settings):
    client.post("/v1/admin/kids", headers=auth(settings.admin_token),
                json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"})
    r = client.post("/v1/kids/kid1/credits", headers=auth(settings.credit_token),
                    json={"seconds": 600, "reason": "test", "idempotency_key": "c1"})
    assert r.status_code == 200
    r = client.post("/v1/kids/kid1/adjustments", headers=auth(settings.credit_token),
                    json={"seconds": -60, "reason": "fix", "idempotency_key": "a1"})
    assert r.status_code == 401

def test_patch_kid_active_and_ledger_endpoint(client, settings):
    client.post("/v1/admin/kids", headers=auth(settings.admin_token),
                json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"})
    client.post("/v1/kids/kid1/credits", headers=auth(settings.admin_token),
                json={"seconds": 600, "reason": "test", "idempotency_key": "c1"})
    r = client.get("/v1/admin/kids/kid1/ledger?limit=10", headers=auth(settings.admin_token))
    assert r.status_code == 200
    assert r.json()[0]["delta_seconds"] == 600
    r = client.patch("/v1/admin/kids/kid1", headers=auth(settings.admin_token),
                     json={"display_name": "Renamed", "active": False})
    assert r.status_code == 200
    assert r.json()["active"] is False

def test_credit_and_adjustment_are_idempotent(client, settings):
    client.post("/v1/admin/kids", headers=auth(settings.admin_token),
                json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"})
    body = {"seconds": 600, "reason": "test", "idempotency_key": "c1"}
    first = client.post("/v1/kids/kid1/credits", headers=auth(settings.admin_token), json=body)
    second = client.post("/v1/kids/kid1/credits", headers=auth(settings.admin_token), json=body)
    assert first.json() == second.json()
    adjust = {"seconds": -60, "reason": "fix", "idempotency_key": "a1"}
    first = client.post("/v1/kids/kid1/adjustments", headers=auth(settings.admin_token), json=adjust)
    second = client.post("/v1/kids/kid1/adjustments", headers=auth(settings.admin_token), json=adjust)
    assert first.json() == second.json()
    assert first.json()["balance_seconds"] == 540
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_admin_api.py tests/test_credits_api.py -v`
Expected: FAIL with 404 or missing routes.

- [ ] **Step 3: Implement the routes**

Follow the exact request and response shapes in spec §9.2-9.4. Validate kid ids with `^[a-z0-9][a-z0-9_-]{0,31}$`, names with length 1-64 and no whitespace. Duplicate names return `409 name_exists`. Credits require a positive integer; adjustments require a nonzero integer and are admin-only. Use idempotency keys for both.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_admin_api.py tests/test_credits_api.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/routes/admin.py src/timeboxd/routes/credits.py src/timeboxd/app.py tests/test_admin_api.py tests/test_credits_api.py
git commit -m "feat: add admin, credit, and adjustment APIs"
```

---

### Task 8: Admin Page, Reaper Lifespan, and Deployment

**Files:**
- Create: `src/timeboxd/static/admin.html`
- Modify: `src/timeboxd/app.py`
- Create: `Dockerfile`, `docker-compose.yml`, `.dockerignore`
- Test: `tests/test_app.py`

**Interfaces:**
- `GET /admin` returns the static HTML with status 200.
- `GET /` redirects to `/admin`.
- `GET /v1/admin/health` returns `{"status": "ok"}` with the admin token.
- The app lifespan starts the reaper loop when `start_reaper=True` and cancels it on shutdown.

- [ ] **Step 1: Write the failing app tests**

```python
def test_admin_page_is_served(client):
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "Timebox Admin" in resp.text

def test_root_redirects_to_admin(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert resp.headers["location"] == "/admin"

def test_health_requires_admin_token(client, settings):
    assert client.get("/v1/admin/health").status_code == 401
    resp = client.get("/v1/admin/health", headers=auth(settings.admin_token))
    assert resp.json() == {"status": "ok"}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_app.py -v`
Expected: FAIL with 404 on `/admin`.

- [ ] **Step 3: Implement the page, lifespan, and container files**

The admin page is one HTML file with a token field stored in `sessionStorage`, a kid list, balance cards, +5/+15/+30 buttons, a signed custom-minutes field, add-kid and add-name forms, and a recent ledger table. Use `fetch` and `Authorization: Bearer`. No build step.

Add the reaper as an asyncio task in the app lifespan. The task sleeps `reaper_interval_seconds`, opens a transaction, calls `reap_stale_sessions`, and logs the count. In tests, `start_reaper=False`.

Write a Dockerfile based on `python:3.12-slim`, install the package, expose 8088, and run `uvicorn timeboxd.app:app --host 0.0.0.0 --port 8088`. Write a Compose file with a `./data:/data` volume, port `8088:8088`, and the environment variables from spec §13.1.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_app.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/timeboxd/static/admin.html src/timeboxd/app.py Dockerfile docker-compose.yml .dockerignore tests/test_app.py
git commit -m "feat: add admin page, reaper lifespan, and deployment files"
```

---

### Task 9: Mod State and HTTP Client

**Files:**
- Create: `mod/timebox/mod.conf`, `mod/timebox/state.lua`, `mod/timebox/api.lua`
- Create: `tests/mod/stub_core.lua`, `tests/mod/test_state.lua`, `tests/mod/test_api.lua`

**Interfaces:**
- State: `State.new(core, dir)` returns an object with `get_client_id()`, `read_pending(player_name)`, `write_pending(player_name, data)`, `clear_pending(player_name)`.
- API: `Api.new(core, http, base_url, token)` returns an object with `start(luanti_name, client_id, world_name, callback)`, `heartbeat(session_id, luanti_name, callback)`, `finish(session_id, luanti_name, reported_elapsed_seconds, callback)`.
- Callback signature: `callback(result: table | nil, error_code: string | nil)`.

- [ ] **Step 1: Write the failing Lua tests**

`test_state.lua`:
```lua
local State = dofile("mod/timebox/state.lua")
local core = dofile("tests/mod/stub_core.lua").new()
local s = State.new(core, "/tmp/timebox-test-state")
assert(s.get_client_id() == s.get_client_id())
s.write_pending("kid1", {session_id = "abc", reported_elapsed_seconds = 12})
local p = s.read_pending("kid1")
assert(p.session_id == "abc" and p.reported_elapsed_seconds == 12)
s.clear_pending("kid1")
assert(s.read_pending("kid1") == nil)
```

`test_api.lua`:
```lua
local Api = dofile("mod/timebox/api.lua")
local http = { requests = {} }
function http.fetch(req, cb)
    table.insert(http.requests, req)
    cb({succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 600}})
end
local api = Api.new({write_json = function(t) return t end, parse_json = function(t) return t end}, http, "http://nas:8088", "tok")
api.start("kid1", "c1", "w1", function(result, err)
    assert(err == nil and result.session_id == "s1")
end)
assert(http.requests[1].url == "http://nas:8088/v1/play/sessions")
assert(http.requests[1].headers["Authorization"] == "Bearer tok")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `lua5.4 tests/mod/test_state.lua` and `lua5.4 tests/mod/test_api.lua`
Expected: FAIL with missing module. If `lua5.4` is not installed, install it first (Fedora: `sudo dnf install lua`; Debian/Ubuntu: `sudo apt-get install lua5.4`).

- [ ] **Step 3: Implement the state and API modules**

`state.lua` uses `core.safe_file_write` and `core.serialize`/`core.deserialize` for the pending file, sanitizes player names to `[%w_-]`, and creates the directory with `core.mkdir`. `api.lua` builds the request table, adds the bearer token and JSON content type, calls `http.fetch` with a 5-second timeout, and maps network/timeout/HTTP errors to the callback error code.

- [ ] **Step 4: Run the tests**

Run: `lua5.4 tests/mod/test_state.lua && lua5.4 tests/mod/test_api.lua`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add mod/timebox tests/mod
git commit -m "feat: add mod state and HTTP client"
```

---

### Task 10: Mod Lifecycle and UI

**Files:**
- Create: `mod/timebox/init.lua`, `mod/timebox/ui.lua`
- Create: `tests/mod/manual.md`
- Modify: `mod/timebox/mod.conf`

**Interfaces:**
- Consumes: `State.new`, `Api.new`.
- Produces: `ui.update_hud(player, remaining_seconds)`, `ui.notify(player, remaining_seconds)`, `ui.kick(player, message)`.
- Lifecycle: join -> settle pending -> start -> heartbeat/local deadline -> end/leave.

- [ ] **Step 1: Write the manual checklist**

Create `tests/mod/manual.md` with these cases:
- Start a local world with the mod and a fake service; the HUD shows the balance.
- Drop the balance to 20 seconds; the player is kicked within 30 seconds and the service records the usage.
- Credit minutes while playing; the next heartbeat extends the HUD and the kick does not fire.
- Switch worlds; the old session ends and the new world starts with the same balance.
- Stop the service; joining is refused, and an active session is kicked at the local deadline.
- Restart the service; the next heartbeat recovers or starts a new session.
- Rename the Luanti player to an unregistered name; joining is refused.

- [ ] **Step 2: Run the checklist to verify the current state fails**

Run the checklist against the not-yet-implemented mod. Expected: the mod does not load or does nothing.

- [ ] **Step 3: Implement the mod lifecycle**

`init.lua` requests the HTTP API at load time, reads `timebox.service_url`, `timebox.token`, and `timebox.heartbeat_seconds`, constructs `State` and `Api`, and registers join/leave/shutdown callbacks. Store per-player session state: `session_id`, `remaining`, `started_us`, heartbeat job, deadline job, HUD id. Schedule the heartbeat at `min(heartbeat_seconds, max(1, remaining))`. On `200`, update the deadline and write the pending state. On `410`, branch on `close_reason`: `replaced` kicks, `stale` calls `start` again, `ended` kicks. On `404`, kick and clear the pending state. On network error, keep the deadline and retry. At the local deadline, make one final heartbeat, then kick if it returns `stop` or fails. On leave/shutdown, write the final elapsed time and call `finish`.

`ui.lua` adds a text HUD, updates it, sends chat warnings at 5 and 1 minutes, and kicks with a reason.

- [ ] **Step 4: Run the manual checklist**

Run the checklist on Fedora against a test service. Expected: all cases pass. Record any deviations in the checklist.

- [ ] **Step 5: Commit**

```bash
git add mod/timebox tests/mod/manual.md
git commit -m "feat: add mod lifecycle, HUD, and kick behavior"
```

---

### Task 11: Install Script, README, and Final Verification

**Files:**
- Create: `scripts/install_mod.sh`
- Modify: `README.md`
- Test: `tests/test_install_script.py`

**Interfaces:**
- `scripts/install_mod.sh <game-dir>` copies `mod/timebox` to `<game-dir>/mods/timebox` and prints the required `minetest.conf` lines.
- The script exits 2 with a usage message when the argument is missing.

- [ ] **Step 1: Write the failing install script test**

```python
def test_install_script_copies_mod(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    subprocess.run(["bash", "scripts/install_mod.sh", str(game)], check=True)
    assert (game / "mods" / "timebox" / "mod.conf").exists()

def test_install_script_requires_argument():
    result = subprocess.run(["bash", "scripts/install_mod.sh"], capture_output=True, text=True)
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest tests/test_install_script.py -v`
Expected: FAIL with missing script.

- [ ] **Step 3: Implement the script and README**

The script uses `set -euo pipefail`, resolves its own directory, copies the mod with `cp -a`, and prints the config block. The README covers: service setup, environment variables, admin page, adding kids and Luanti names, installing the mod per game, the `minetest.conf` lines, and the manual test checklist. Include the exact commands to run the tests and start the service.

- [ ] **Step 4: Run the full suite**

Run: `pytest -v`
Expected: PASS for all service and install tests. Run the Lua tests and the manual checklist on Fedora.

- [ ] **Step 5: Commit**

```bash
git add scripts/install_mod.sh README.md tests/test_install_script.py
git commit -m "docs: add mod installer and setup guide"
```

---

## Self-Review Notes

- Spec §9.4 admin endpoints are covered by Task 7; the admin page in Task 8 is the only UI.
- The mod's per-game installation is covered by Task 11.
- The service never exposes the database; only Task 8's Docker volume does.
- The mod's local deadline and pending state are manual-tested in Task 10; the service side is unit-tested in Tasks 4-5.
- If Lua is unavailable in the implementation environment, install it before Task 9; the tests are small and do not need Luanti itself.
