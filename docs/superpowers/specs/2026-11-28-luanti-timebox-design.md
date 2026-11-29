# Luanti Timebox - design

**Date:** 2026-11-28
**Status:** approved for implementation on 2026-11-29, scope limited to the `timebox` mod, the NAS service, and the parent page. The custom main menu, OS hardening, and engine fork are deferred.
**Working title:** Luanti Timebox
**Target:** Fedora desktop, local Luanti worlds, a small NAS-hosted service

## 1. Intent and why

The children should have one shared playtime budget for Luanti across all the local worlds they create or switch between. A small Luanti mod runs inside each local world, calls a NAS-hosted service, and kicks the player when the balance reaches zero. A parent adds minutes from a browser.

The educational game and the rules that decide when minutes are earned are out of scope. This service only stores and enforces a balance. Anything that can call the credit endpoint can add minutes later.

## 2. Goals

- Enforce one global playtime budget per child across all local Luanti worlds.
- Keep the authoritative balance on the NAS, outside the world and outside the Luanti account.
- Make the mod load automatically in worlds created through the normal Luanti client.
- Let a parent add minutes from a phone or browser with minimal effort.
- Survive normal failures: client crash, service restart, network interruption, duplicate requests, world switching.
- Keep the first version small: one Lua mod, one service, one SQLite file, one static admin page.

## 3. Non-goals

- No tamper-proof enforcement. The children are beginners and do not edit files or run another client.
- No mandatory-mod feature in the Luanti engine.
- No NAS-hosted world creation or world management.
- No earning rules, level validation, streaks, caps, or daily reset logic.
- No educational game integration in this build. The credit API is the integration point.
- No in-game purchases, chat integration, or multiplayer server administration.
- No Windows, macOS, Android, or iOS support. The children play on Fedora.

## 4. Anti-goals

- A per-world mod storage that resets when the child switches worlds.
- Giving the mod or the Luanti client direct access to the database.
- A full parental-control dashboard before the basic loop works.
- Trusting the client clock or client-reported elapsed time for normal billing.
- A schema that ties the balance to a Luanti account or a world.

## 5. Constraints

- The children use Fedora and local Luanti worlds.
- The NAS is always on and reachable on the LAN.
- Luanti accounts are per world. The mod identifies the child by the Luanti player name registered in the service.
- Luanti server mods can make HTTP requests only if the mod is listed in `secure.http_mods` and the engine was built with cURL.
- A local world loads the mod only if the mod is part of the game or enabled in the world. The parent installs it in the game used for local worlds, so new worlds inherit it.
- The mod can kick a player but cannot terminate the Luanti process. The children are not expected to rejoin repeatedly after a kick.

## 6. Approaches considered

### 6.1 Enforcement

- **Local Luanti mod (chosen).** Runs inside each local world, calls the service, shows the balance, and kicks at zero. It covers world switching because every world starts a new session against the same per-child balance. It is not tamper-proof, which is accepted.
- **Launcher wrapper (rejected for now).** It times the whole client process and covers even worlds without the mod, but it is not a mod and needs a separate desktop launcher. It remains a fallback if the children later learn to bypass the mod.
- **NAS server mod (out of scope).** It would be genuinely mandatory for server worlds, but the children are playing local worlds and the user rejected the server-side world manager.
- **Engine-level mandatory mod (rejected).** It would require a fork, signature verification, and client lockdown. The children are beginners, so the cost is not justified.

### 6.2 Storage

- **SQLite behind a small HTTP service (chosen).** One container, one database file, WAL mode, simple backup. The service is the only writer.
- **Existing Postgres behind the same service (viable, deferred).** Useful if the NAS already runs Postgres and the parent wants SQL dashboards. The API hides the choice.
- **Direct database access from the mod (rejected).** It puts database credentials on the child's machine, couples the mod to the schema, and makes SQLite-over-NFS unsafe.

### 6.3 Parent interface

- **Minimal browser admin page (chosen).** A single static HTML page served by the service, protected by an admin token. Works on a phone. No frontend build step.
- **CLI script only (viable, not chosen).** Easy, but less convenient for a parent on a phone. The same API remains scriptable with `curl`.
- **Full dashboard (out of scope).** Charts, history, per-day rules, and multi-parent accounts are not needed for the first version.

### 6.4 Implementation

- **Service:** Python 3.12, FastAPI, SQLite. Familiar from the `su-tu` project and easy to read.
- **Mod:** Lua, packaged as a normal Luanti mod. No engine patch.
- **Admin page:** One static HTML file with small vanilla JavaScript. It calls the JSON API.
- **Deployment:** Docker Compose on the NAS with a persistent volume. The mod is installed into the Fedora game directory.

## 7. Architecture

```text
Fedora desktop                              NAS
+---------------------------+               +---------------------------+
| Luanti local world        |               | timeboxd (FastAPI)        |
|   timebox mod  -----------+-- HTTP API -->|        |                  |
|   (kick at zero)          |               |        v                  |
|                           |               | SQLite: /data/timebox.db  |
| Luanti client             |               |                           |
+---------------------------+               | admin page (static HTML)  |
                                            | parent grants minutes     |
                                            +---------------------------+
```

- The mod is the enforcement point for local worlds. It starts a session on join, heartbeats usage, and kicks the player when the service says stop.
- The service owns the balance. It computes elapsed time from its own clock; it does not trust a client-reported duration for normal billing.
- The balance is keyed by child, not by world or Luanti account. Switching worlds starts a new session against the same balance.
- The Luanti server is local (singleplayer). It does not need database access.

## 8. Data model

SQLite, `PRAGMA foreign_keys = ON`, WAL mode. All timestamps are UTC epoch seconds.

```sql
CREATE TABLE kids (
    id              TEXT PRIMARY KEY,              -- stable slug, e.g. "kid1"
    display_name    TEXT NOT NULL,
    balance_seconds INTEGER NOT NULL DEFAULT 0 CHECK (balance_seconds >= 0),
    created_at      INTEGER NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE kid_names (
    kid_id          TEXT NOT NULL REFERENCES kids(id),
    luanti_name     TEXT NOT NULL UNIQUE,          -- exact Luanti player name
    created_at      INTEGER NOT NULL,
    PRIMARY KEY (kid_id, luanti_name)
);

CREATE TABLE ledger (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kid_id          TEXT NOT NULL REFERENCES kids(id),
    delta_seconds   INTEGER NOT NULL,              -- positive credit, negative usage
    kind            TEXT NOT NULL CHECK (kind IN ('credit', 'usage', 'adjustment')),
    reason          TEXT,
    session_id      TEXT,
    idempotency_key TEXT,
    created_at      INTEGER NOT NULL,
    UNIQUE (kid_id, idempotency_key)
);

CREATE TABLE sessions (
    id                TEXT PRIMARY KEY,            -- random UUID
    kid_id            TEXT NOT NULL REFERENCES kids(id),
    client_id         TEXT NOT NULL,               -- stable UUID from the mod data dir
    started_at        INTEGER NOT NULL,
    last_heartbeat_at INTEGER NOT NULL,
    ended_at          INTEGER,
    charged_seconds   INTEGER NOT NULL DEFAULT 0,
    allowance_seconds INTEGER NOT NULL DEFAULT 0,
    close_reason      TEXT,
    world_name        TEXT                         -- optional audit metadata
);

CREATE UNIQUE INDEX one_active_session_per_kid
    ON sessions(kid_id) WHERE ended_at IS NULL;
```

Key rules:

- **There is no `world_id` in `kids` or `ledger`.** The balance belongs to the child. `world_name` is free-form audit metadata on a session only.
- **`kid_names` maps one or more Luanti names to one child.** A child can have a different name in each game, and all names share one balance. A name can belong to only one child.
- `kids.balance_seconds` is a transactionally updated cache. The ledger is the audit trail and the source of truth. On startup, the service verifies that the cached balance equals the ledger sum and rebuilds it if not.
- A credit is a positive ledger row plus a balance increment. A usage charge is a negative ledger row plus a balance decrement, clamped at zero.
- `sessions.allowance_seconds` is the maximum total charge for that session. It starts at the balance at session start and grows if a parent adds minutes while the session is online. It is the cap for late settlement after a network interruption.
- `sessions.client_id` is a stable UUID generated by the mod on first run and stored in the Luanti mod data directory. It identifies the same client across worlds, so a world switch can replace its own session while a second device is refused.
- `UNIQUE (kid_id, idempotency_key)` makes credits retry-safe. Multiple `NULL` keys are allowed in SQLite.
- The partial unique index enforces one active session per child.

## 9. API

All API requests and responses are JSON. Authentication is `Authorization: Bearer <token>`.

### 9.1 Play API (mod token)

The mod uses one shared `MOD_TOKEN` configured on the Fedora client. The token is not tied to a child; the child is identified by `luanti_name` and must be registered in the service.

```text
POST /v1/play/sessions
  body: { luanti_name, client_id, world_name? }
  -> 201 { session_id, remaining_seconds, heartbeat_seconds }
  -> 403 { error: "unknown_player" }    when the name is not registered
  -> 403 { error: "inactive_player" }   when the child is disabled
  -> 403 { error: "no_time" }           when the balance is zero
  -> 409 { error: "already_playing" }   when another client is active
  -> 401 { error: "invalid_token" }

POST /v1/play/sessions/{session_id}/heartbeat
  body: { luanti_name }
  -> 200 { remaining_seconds, stop }
  -> 403 { error: "inactive_player" }   when the child was disabled
  -> 404 { error: "not_found" }         when the session id is unknown
  -> 410 { error: "session_closed", close_reason: "replaced" | "stale" | "ended" }

POST /v1/play/sessions/{session_id}/end
  body: { luanti_name, reported_elapsed_seconds? }
  -> 200 { remaining_seconds, charged_seconds }
  -> 403 { error: "unknown_player" }
  -> 404 { error: "not_found" }        when the session id is unknown
```

- `start` resolves `luanti_name` to a kid and checks for an active session:
  - **No active session:** create one.
  - **Active session with the same `client_id`:** settle it with `min(now - last_heartbeat_at, REAPER_GRACE_SECONDS)`, close it with `close_reason = 'replaced'`, and create the new session. This is a world switch or a client restart on the same machine.
  - **Active session with a different `client_id` and a recent heartbeat:** return `409 already_playing`. A second device does not fight the first.
  - **Active session with a different `client_id` but stale:** settle it with the interim grace, close it with `close_reason = 'stale'`, and create the new session.
- The old world's next heartbeat receives `410` with `close_reason = 'replaced'`; the mod kicks any remaining player instead of retrying. This prevents two live worlds from replacing each other in a loop.
- `start` records `allowance_seconds = balance_seconds` at start.
- `heartbeat` verifies that the session belongs to the named kid, computes `elapsed = now - last_heartbeat_at`, charges `min(elapsed, balance_seconds)`, updates the session and balance in one transaction, and returns the new balance. After charging, `allowance_seconds` is raised to `charged_seconds + remaining_seconds` so a mid-session credit extends the cap. `stop` is true when the balance is zero.
- `end` performs one final charge, closes the session, and is idempotent. The mod may include `reported_elapsed_seconds`, its monotonic total play time for the session. For a session already closed, a late `end` from the matching kid settles the unbilled part:
  - **`close_reason = 'stale'`:** `target = min(reported_elapsed_seconds, allowance_seconds)`. The reaper's `ended_at` is only when the service noticed the silence, not when the child stopped playing, so it must not cap the report.
  - **`close_reason = 'replaced'`:** `target = min(reported_elapsed_seconds, ended_at - started_at, allowance_seconds)`. The session was replaced at `ended_at`, so time after that belongs to the new session.
  - **No report:** do not charge beyond the interim grace.
  - Charge `min(target - charged_seconds, balance_seconds)`. It does not reopen the session. If the session was closed normally, return the stored result. If it is older than `SETTLEMENT_WINDOW_SECONDS` (default 24 hours), return the stored result without further charge.
- A parent credit during play is visible on the next heartbeat. The mod extends its local timer.

### 9.2 Credit API (credit or admin token)

```text
POST /v1/kids/{kid_id}/credits
  body: { seconds, reason, idempotency_key }
  -> 200 { balance_seconds, ledger_id }
```

- `seconds` must be a positive integer.
- `idempotency_key` is required. Replaying the same key returns the existing result and does not double-credit.
- A dedicated `CREDIT_TOKEN` is intended for the future educational game. For the first version, the admin page uses the admin token.

### 9.3 Adjustment API (admin token)

```text
POST /v1/kids/{kid_id}/adjustments
  body: { seconds, reason, idempotency_key }
  -> 200 { balance_seconds, ledger_id }
```

- `seconds` is a nonzero integer, positive or negative.
- The balance is clamped at zero: if the deduction is larger than the balance, the ledger records the actual deduction.
- `idempotency_key` is required, with the same rules as credits.
- This exists so a mistyped credit can be corrected without direct database access. The admin page exposes it as a "Subtract" or signed custom-minutes field.

### 9.4 Admin API (admin token)

```text
GET  /v1/admin/kids
POST /v1/admin/kids                         { id, display_name, luanti_name? }
PATCH /v1/admin/kids/{kid_id}               { display_name?, active? }
POST /v1/admin/kids/{kid_id}/names          { luanti_name }
DELETE /v1/admin/kids/{kid_id}/names/{luanti_name}
GET  /v1/admin/kids/{kid_id}/ledger?limit=50
GET  /v1/admin/sessions?active=true
GET  /v1/admin/health
```

The admin page is served at `/admin`. It is a single static HTML file. It asks for the admin token, stores it in `sessionStorage`, and calls the JSON API. No server-side sessions or cookies are needed. A malicious page cannot read another origin's `sessionStorage`, so this avoids CSRF without extra machinery.

### 9.5 Errors

Use stable machine-readable codes: `invalid_token`, `unknown_player`, `inactive_player`, `no_time`, `session_closed`, `not_found`, `validation_error`, `service_unavailable`. Human-readable messages are secondary.

## 10. The mod

The mod is a normal Luanti mod named `timebox`. It is installed in each game the children use for local worlds, so every new world created with those games loads it. It has no third-party Lua dependencies; it uses the engine HTTP API.

### 10.1 Installation

- Copy `timebox` into the game's `mods` directory, for example `<game>/mods/timebox`. New worlds created with that game enable its mods by default.
- If the system game directory is not writable, copy the game into the user data directory and install the mod there. The children create worlds with that copy.
- In the client's `minetest.conf`, add:

```ini
secure.http_mods = timebox
timebox.service_url = http://nas.local:8088
timebox.token = <MOD_TOKEN>
timebox.heartbeat_seconds = 30
```

- For existing worlds, add `load_mod_timebox = true` to `world.mt`, or enable it through the world configuration screen.
- If the children use more than one game, install the mod in each game. If they use one game and do not change it, the mod is always present.

### 10.2 Behavior

1. On mod load, call `minetest.request_http_api()`. If it returns nil, log a clear error and disable the mod's enforcement. The parent must fix `secure.http_mods`. Read or create a stable `client_id` in `core.get_mod_data_path()/timebox/client_id`.
2. On `register_on_joinplayer`, settle any pending state for this player before starting a new session:
   - If `core.get_mod_data_path()/timebox/pending-<player>.dat` exists, call `POST /end` with its session id and reported elapsed time. Clear the file on success or `404`. This is how an offline or crashed session is billed on the next join.
   - Call `POST /v1/play/sessions` with the player name, `client_id`, and world name.
   - `unknown_player` or `inactive_player`: kick with "Ask a parent to set up your Luanti account."
   - `no_time`: kick with "No time left. Ask a parent to add minutes."
   - `already_playing`: kick with "Luanti is already being played in another world or device."
   - Network error or 5xx: kick with "The time server is unavailable. Try again later." Fail closed.
   - Success: store the session id, remaining seconds, and world name. Write the pending state file. Start a local deadline timer and a heartbeat loop.
3. Heartbeat every `min(heartbeat_seconds, max(1, remaining_seconds))`:
   - Call `POST /heartbeat` with the player name.
   - `200`: update the local deadline from `remaining_seconds`. Write the pending state file with the monotonic elapsed time. If `stop` is true, kick with "Time's up." Refresh the HUD.
   - `410`: inspect `close_reason`.
     - `replaced`: another world or device took over. Kick with "You started playing in another world or device." Clear the pending state.
     - `stale`: the session was reaped. Try `start` once with the same `client_id`. If it returns a session, continue with the new session. If it returns `no_time`, `unknown_player`, `inactive_player`, or `already_playing`, kick. If the network fails, keep the local deadline.
     - `ended`: the session was closed normally. Kick and clear the pending state.
   - `403`: kick with "Ask a parent to check your timebox account."
   - `401`: log an error and kick with "Timebox is not configured."
   - `404`: the session is unknown. Kick and clear the pending state.
   - `5xx` or network failure: keep the local deadline. Do not extend it. Retry on the next heartbeat.
4. The local deadline is a `minetest.after(remaining_seconds, ...)` timer. Each successful heartbeat cancels and reschedules it. When the deadline fires, make one final heartbeat before kicking:
   - If it returns more time, continue with the new deadline.
   - If it returns `stop`, or the request fails, kick with "Time's up." This catches a parent credit in the final heartbeat interval.
5. On `register_on_leaveplayer` and `register_on_shutdown`, write the final monotonic elapsed time to the pending state file and call `POST /end` with the session id, player name, and reported elapsed time. Clear the file on success. If the request fails, leave it so the next join settles it.
6. HUD and chat:
   - Show a small HUD text with remaining minutes.
   - Send a chat message at 5 minutes and 1 minute remaining if those thresholds are crossed.
   - These are conveniences; enforcement does not depend on them.
7. The mod uses one HTTP request at a time per player. It ignores a heartbeat callback if the player has already left or the session has changed.

### 10.3 World switching

- When the child leaves a world, the mod ends the session. When they join another world, the mod starts a new session against the same balance.
- If the old session is still open because the client crashed or the world did not shut down cleanly, `start` with the same `client_id` replaces it after charging at most one reaper grace. The new world's balance is correct.
- If the old session is still heartbeating from a different `client_id`, `start` returns `409 already_playing` and the mod kicks the second client. The old world's next heartbeat returns `410 close_reason = replaced`; if the player is somehow still there, the mod kicks them. This prevents two live worlds from sharing one budget at the same time.

### 10.4 Multiple children

- Each child can have one or more Luanti names registered, one per game. All names map to the same child and the same budget.
- If two children share one Luanti name, they share one budget. The parent should register distinct names.
- The service allows one active session per child. Two different children can play at the same time; each has their own session and balance.

## 11. Admin page

A single `admin.html` served by the service:

- Token field, remembered for the tab only.
- Kid cards with display name, balance in minutes, active-session status, and the list of registered Luanti names.
- Buttons: +5, +15, +30 minutes, and a custom signed minutes field. Positive amounts post a credit; negative amounts post an adjustment. Each uses a generated idempotency key.
- "Add kid" form with display name and an optional first Luanti name.
- Per-kid "Add Luanti name" form and remove buttons, so one child can register a name per game.
- Edit form for display name and active/inactive.
- Recent ledger table per kid.

No framework, no build step, no charts. The page is mobile-friendly with plain CSS.

## 12. Security and failure model

- **Trust boundary:** the NAS service and its database are trusted. The Fedora client is not trusted to report elapsed time for normal billing; it only sends heartbeats, and the service measures the intervals. The `reported_elapsed_seconds` value is used only for late settlement after an interruption and is capped by the session allowance and wall-clock time.
- **Tokens:** one shared `MOD_TOKEN` is configured on the Fedora client. It can start/heartbeat/end sessions for any registered Luanti name. A credit token can only add minutes. The admin token can do everything. All three are environment variables on the NAS and are compared with a constant-time function. No tokens are stored in the database, so rotation means changing the environment variable, restarting the container, and updating the client's `MOD_TOKEN`.
- **Name trust:** the shared mod token means a child who knows the token could claim another registered Luanti name. The children are beginners; this is accepted. The service restricts play to registered names.
- **Transport:** LAN HTTP is acceptable for the first version on a trusted home network. The service can sit behind the existing Traefik with TLS later. Do not expose the service to the internet.
- **Bypass:** a child who disables the mod, edits `world.mt`, or uses a world without the mod can bypass the gate. The parent installs the mod in the game and the children do not tamper. A launcher wrapper remains the fallback if that changes.
- **Service unavailable at join:** fail closed with a kick. No local cached allowance, because a cached allowance is editable by the child.
- **Service unavailable mid-session:** the mod's local deadline kicks the player at the last known balance. Heartbeats keep retrying and the pending state file keeps the last reported elapsed time. When the service returns, the mod settles the session; if it was reaped, the next `start` replaces it or the mod kicks if there is no time.
- **Client crash or world shutdown:** the session is reaped after `STALE_AFTER_SECONDS` (default 90). The reaper charges an interim grace of `REAPER_GRACE_SECONDS` (default 30) and closes the session. On the next join, the mod's pending state file lets a late `end` settle the reported elapsed time. A stale close uses the report; a replaced close is capped at `ended_at - started_at`. If the client process was killed before writing the file, only the interim grace is billed.
- **Service restart:** sessions and balances are in SQLite. An open session can continue if it is not stale. If it was reaped, `410 close_reason = stale` makes the mod start a new session and continue. `410 close_reason = replaced` makes it kick, so two live clients do not fight. No manual client restart is required.
- **Second client or second world:** `start` returns `409 already_playing` while the first session is heartbeating from a different `client_id`. A world switch on the same client uses the same `client_id` and replaces its own session.
- **Parent credit during play:** the next heartbeat returns a higher balance; the mod extends the local timer.
- **Duplicate credits:** idempotency keys.
- **Duplicate heartbeats:** a retried heartbeat sees the updated `last_heartbeat_at` and charges approximately zero.
- **Clock changes:** the service uses its own clock. The mod uses `minetest.get_us_time()` or a monotonic equivalent for its local timer and reported elapsed time.
- **Database consistency:** all balance changes happen in a single `BEGIN IMMEDIATE` transaction that inserts the ledger row and updates the cached balance. Startup verification rebuilds the cache from the ledger if they disagree.

### 12.1 Session reaper

- Runs every 30 seconds and at startup.
- A session is stale when `ended_at IS NULL` and `last_heartbeat_at < now - STALE_AFTER_SECONDS` (default 90 seconds).
- On stale: charge `min(now - last_heartbeat_at, REAPER_GRACE_SECONDS)` (default 30 seconds), capped at the balance, insert a usage ledger row, set `ended_at`, and set `close_reason = 'stale'`.
- A late `end` from the matching kid settles the rest up to `allowance_seconds`, using the reported monotonic play time. For a `stale` close, the report is not capped by `ended_at`; for a `replaced` close, it is capped at `ended_at - started_at`. If no report is present, only the interim grace is billed.
- `start` replaces an active session only when it belongs to the same `client_id` or is stale, using the same interim-grace rule, then creates the new session. A fresh session from a different `client_id` returns `409 already_playing`.
- The interim grace avoids overcharging a client that crashed immediately after its last heartbeat. Late settlement closes the gap for a client that was merely offline.

## 13. Deployment

### 13.1 NAS

`docker-compose.yml` with one service:

```text
timeboxd
  image: built locally
  ports: 8088:8088
  volumes: ./data:/data
  environment:
    ADMIN_TOKEN: <long random>
    MOD_TOKEN: <long random>
    CREDIT_TOKEN: <long random, optional>
    STALE_AFTER_SECONDS: 90
    REAPER_GRACE_SECONDS: 30
    SETTLEMENT_WINDOW_SECONDS: 86400
    HEARTBEAT_SECONDS: 30
```

- SQLite file: `/data/timebox.db`.
- Daily backup with `sqlite3 /data/timebox.db ".backup '/backups/timebox-YYYY-MM-DD.db'"`, keep 7 days.
- Optional: put it behind the existing Traefik with a `timebox.lan` host and TLS.
- The Luanti server is local on Fedora. The timebox does not manage it.

### 13.2 Fedora desktop

- Install the `timebox` mod into each game's `mods` directory. New worlds created with those games enable it by default.
- Set `secure.http_mods`, `timebox.service_url`, `timebox.token`, and `timebox.heartbeat_seconds` in `minetest.conf`.
- Existing worlds: enable `timebox` in `world.mt` or through the world configuration screen.
- Use a DHCP reservation or mDNS name for the NAS so the service URL is stable.
- The parent creates the Luanti accounts and registers the same names in the admin page.

## 14. Testing

- Unit tests for the ledger: credit, debit, adjustment, clamp at zero, idempotent credit, startup cache rebuild.
- Session tests with a fake clock: start, heartbeat, zero, end, stale reaper, late settlement after a stale close with a long offline report, settlement capped at `allowance_seconds`, late settlement after a replacement capped at `ended_at`, settlement with and without a reported elapsed time, settlement window expiry, start replacing a same-client session, start refusing a different live client, one active session.
- API tests with FastAPI `TestClient`: token scopes, `unknown_player`, `inactive_player`, `no_time`, `already_playing`, `session_closed` with each `close_reason`, late `end` on a stale session, validation.
- Name mapping tests: multiple Luanti names per child share one balance; a duplicate name is rejected; removing a name stops new sessions for it.
- Mod tests with a fake HTTP service and a headless Luanti server: join, heartbeat, kick at zero, service unavailable at join, service unavailable mid-session, pending-state settlement on next join, world switch with the same `client_id`, second client rejection, `410` handling for `stale` and `replaced`, final heartbeat at the deadline.
- Manual tests: create a new local world, verify the mod loads, switch worlds, create a second world, parent credit mid-session, parent subtract, service restart, mod disabled, unknown name.
- No automated test requires a real NAS.

## 15. Out of scope and future

- Educational game integration: the `POST /v1/kids/{id}/credits` endpoint is ready. The game's backend should hold the credit token. A static client-side game must not.
- Daily base allowance or earning rules: an external scheduler or the game can credit minutes.
- Launcher wrapper: a fallback if the children later learn to bypass the mod. It times the client process and covers worlds without the mod.
- NAS-hosted worlds and a world manager: explicitly out of scope after the server-side approach was rejected.
- Engine-level mandatory mods: explicitly out of scope. A custom game can bundle the mod if the parent wants a stronger default.
- Kiosk hardening: a dedicated desktop session or a restricted launcher if tamper resistance becomes necessary.
- Android: not supported.

## 16. Open questions

1. **Games (resolved):** the children play multiple games, and the parent installs the mod in each one. Each game's player name is registered under the child in `kid_names`.
2. **Names:** multiple names per child are supported, so a different name in each game is fine. If two children share one name, they share one budget.
3. **Should the mod show a HUD countdown, or only chat warnings?** Both are cheap; the design assumes both. The parent can turn them off later.

## 17. Decisions made

- Local-world Luanti mod is the enforcement point. No launcher wrapper in the first version.
- Global budget per child, keyed by one or more registered Luanti player names (one per game). No world scope.
- SQLite behind a small FastAPI service. The database is never exposed directly.
- `start` replaces the child's active session only when it belongs to the same `client_id` or is stale; a different live client gets `409 already_playing`.
- The mod keeps a stable `client_id` and a pending session state file in the Luanti mod data directory. The next join settles an interrupted session before starting a new one.
- One active session per child.
- Fail closed when the service is unreachable at join; the mod's local deadline is the safety net mid-session.
- Offline play is billed on reconnect through late settlement, capped by the session allowance and the mod's reported monotonic play time. A stale close uses the report; a replaced close is additionally capped at `ended_at - started_at`. Without a report, only the reaper's interim grace is billed.
- Reaper: stale after 90 seconds, interim grace 30 seconds, runs every 30 seconds; late settlement window 24 hours.
- The mod uses one shared `MOD_TOKEN`, an environment variable on the NAS, and registered Luanti names. Admin and credit tokens are also environment variables. Tamper resistance is out of scope.
- The admin page supports credits and negative adjustments so a mistaken grant can be corrected.
- Minimal static admin page for parent credits; API remains scriptable.
- Python/FastAPI for the service; Lua for the mod; Docker Compose on the NAS.
- Out of scope: earning rules, educational game integration, server-side world management, engine forks, multi-platform clients.
