# Luanti Timebox

A global playtime budget for local Luanti worlds. A small Luanti mod runs inside
each world, calls a service on the NAS, and kicks the player when the balance
reaches zero. A parent adds or subtracts minutes from a browser.

The balance is per child, not per world or per Luanti account. Switching worlds
or creating a new one does not reset it.

## What is here

```text
src/timeboxd/       FastAPI service, SQLite schema, admin page
mod/timebox/        Luanti mod
scripts/install_mod.sh
tests/              service, API, Lua module, and installer tests
docs/superpowers/   design and implementation plan
```

## Service quick start

On the NAS, from this directory:

```bash
export ADMIN_TOKEN="$(openssl rand -hex 32)"
export MOD_TOKEN="$(openssl rand -hex 32)"
export CREDIT_TOKEN="$(openssl rand -hex 32)"   # optional, for future game integration
docker compose up -d --build
```

Open `https://luanti.lan.plevka.cz/admin`, enter `ADMIN_TOKEN`, and:

1. Add a kid with a display name and one Luanti player name.
2. Add another Luanti name for each additional game.
3. Grant minutes with the +5, +15, or +30 buttons, or the signed custom field.

The compose service joins the external `traefik` network and is routed through
Traefik at `https://luanti.lan.plevka.cz`. It uses `websecure`, the `le-dns`
certificate resolver, the existing `lan-only@file` middleware, and local secure
headers. The hostname must resolve to the NAS and be registered for the
`le-dns` acme-dns challenge.

The service stores data in `./data/timebox.db`. Back it up with:

```bash
sqlite3 data/timebox.db ".backup 'data/timebox-$(date +%F).db'"
```

## Releases

Bump `version` in `pyproject.toml`, then create and push a tag:

```bash
git tag v0.1.0
git push origin v0.1.0
```

The `Release` workflow runs the tests, builds the Python wheel/sdist, packages
`timebox-mod.zip`, publishes the service image to
`ghcr.io/<owner>/luanti-timebox:<tag>`, and creates a GitHub Release. The
release contains the mod zip, the Python artifacts, and generated release
notes. The first GHCR package may need to be made public in the repository's
package settings.

## Install the mod

Install it into each game the children use:

```bash
bash scripts/install_mod.sh ~/.minetest/games/<game-dir>
```

Or download `timebox-mod.zip` from a GitHub Release and extract it so the folder
`<game-dir>/mods/timebox/` exists:

```bash
unzip timebox-mod.zip -d ~/.minetest/games/<game-dir>/mods/
```

If the system game directory is not writable, copy the game into the user data
directory first and install the mod there. Then add these lines to the client's
`minetest.conf`:

```ini
secure.http_mods = timebox
timebox.service_url = https://luanti.lan.plevka.cz
timebox.token = <MOD_TOKEN>
timebox.heartbeat_seconds = 30
```

For an existing world, add this to its `world.mt`, or enable `timebox` through
the world configuration screen:

```ini
load_mod_timebox = true
```

New worlds created with a game that contains the mod load it by default.

This local install is enough for your own games. Listing the mod on ContentDB
is optional; it only makes it discoverable to other Luanti players. If you want
that, upload the release zip to <https://content.luanti.org/> after the release.

## How it works

- On join, the mod calls `POST /v1/play/sessions` with the player name and a
  stable client id.
- The service resolves the name through `kid_names` and starts a session against
  that child's balance. It records the session's allowance.
- The mod heartbeats every 30 seconds, or sooner when less than 30 seconds
  remain. The service measures elapsed time from its own clock.
- The HUD shows a live countdown. Under 10 minutes it turns soft red; in the
  last minute it pulses red and white.
- At zero, the service returns `stop` and the mod kicks the player.
- On leave, the mod sends a final `end` with its monotonic elapsed time.
- If the service is unreachable at join, the mod refuses to start. If it becomes
  unreachable during play, the mod's local deadline still kicks at the last
  known balance, and a pending state file settles the session on the next join.
- Switching worlds ends one session and starts another. The balance is the same.
  The same client replaces its own session; a second live client gets
  `409 already_playing`.

The service reaps sessions with no heartbeat for 90 seconds and charges a
30-second interim grace. A late `end` can settle the reported elapsed time
within 24 hours.

## Configuration

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `ADMIN_TOKEN` | yes | | Admin page and admin API token |
| `MOD_TOKEN` | yes | | Token used by the Luanti mod |
| `CREDIT_TOKEN` | no | | Token that can add minutes, for a future game backend |
| `TIMEBOX_DB_PATH` | no | `/data/timebox.db` | SQLite file |
| `HEARTBEAT_SECONDS` | no | `30` | Advertised heartbeat interval |
| `STALE_AFTER_SECONDS` | no | `90` | Session silence before the reaper closes it |
| `REAPER_GRACE_SECONDS` | no | `30` | Interim charge for a stale session |
| `SETTLEMENT_WINDOW_SECONDS` | no | `86400` | How long a late `end` can settle |
| `REAPER_INTERVAL_SECONDS` | no | `30` | Reaper loop interval |

## Development

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest -v
```

The Lua state/API tests run through `lupa`, so a standalone Lua binary is not
required. The full Luanti client checklist is in `tests/mod/manual.md`; run it
on Fedora before relying on the mod.

Start the service locally:

```bash
ADMIN_TOKEN=admin MOD_TOKEN=mod TIMEBOX_DB_PATH=/tmp/timebox.db \
  .venv/bin/uvicorn timeboxd.main:app --host 127.0.0.1 --port 8088
```

## Limitations

- This is not tamper-proof. A child who disables the mod, edits `world.mt`, or
  runs another client can bypass it. The design assumes beginners.
- The service is intended for a trusted LAN. Do not expose it to the internet
  without TLS and a review.
- A world that does not include the mod is not enforced.
- The mod kicks a player; it cannot terminate the Luanti process.
