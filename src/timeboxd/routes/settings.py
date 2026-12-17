from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_admin_token
from ..errors import ApiError
from ..play_settings import get_time_mode, set_time_mode, valid_time_mode
from ..schemas import PlaySettingsRequest

router = APIRouter(
    prefix="/api/admin",
    tags=["settings"],
    dependencies=[Depends(require_admin_token)],
)


@router.get("/play-settings")
def get_play_settings(request: Request) -> dict:
    with request.app.state.db.read() as conn:
        return {"time_mode": get_time_mode(conn)}


@router.put("/play-settings")
def put_play_settings(body: PlaySettingsRequest, request: Request) -> dict:
    mode = body.time_mode.strip().lower()
    if not valid_time_mode(mode):
        raise ApiError(
            422,
            "validation_error",
            message="Time mode must be real or game.",
        )
    with request.app.state.db.transaction() as conn:
        set_time_mode(conn, mode, request.app.state.clock())
    return {"time_mode": mode}
