from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .clock import Clock, utc_now
from .config import Settings
from .db import Database
from .errors import ApiError
from .ledger import verify_balances
from .routes import admin, credits, play
from .sessions import reap_stale_sessions

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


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

    async def reaper_loop() -> None:
        while True:
            await asyncio.sleep(settings.reaper_interval_seconds)
            try:
                with db.transaction() as conn:
                    count = reap_stale_sessions(conn, settings, clock())
                if count:
                    logger.info("reaped %d stale sessions", count)
            except Exception:
                logger.exception("reaper failed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if start_reaper:
            try:
                with db.transaction() as conn:
                    count = reap_stale_sessions(conn, settings, clock())
                if count:
                    logger.info("reaped %d stale sessions at startup", count)
            except Exception:
                logger.exception("startup reaper failed")
            task = asyncio.create_task(reaper_loop())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="Luanti Timebox", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.clock = clock

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, **exc.extra},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "validation_error"})

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "admin.html")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/admin")

    app.include_router(play.router)
    app.include_router(admin.router)
    app.include_router(credits.router)
    return app
