from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .clock import Clock, utc_now
from .config import Settings
from .db import Database
from .errors import ApiError
from .ledger import verify_balances
from .routes import play


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    clock: Clock = utc_now,
    start_reaper: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()
    db = db or Database(settings.db_path)
    db.initialize()
    with db.transaction() as conn:
        verify_balances(conn)

    app = FastAPI(title="Luanti Timebox")
    app.state.settings = settings
    app.state.db = db
    app.state.clock = clock

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, **exc.extra},
        )

    app.include_router(play.router)
    return app
