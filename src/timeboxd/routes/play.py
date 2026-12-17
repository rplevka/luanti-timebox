from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_mod_token
from ..errors import ApiError
from ..schemas import EndSessionRequest, HeartbeatRequest, StartSessionRequest
from ..sessions import end_session, heartbeat_session, start_session

router = APIRouter(prefix="/v1/play", tags=["play"])


@router.post("/sessions", status_code=201)
def start(
    body: StartSessionRequest,
    request: Request,
    _: None = Depends(require_mod_token),
) -> dict:
    no_time = None
    with request.app.state.db.transaction() as conn:
        try:
            result = start_session(
                conn,
                request.app.state.settings,
                body.luanti_name,
                body.client_id,
                body.world_name,
                request.app.state.clock(),
                device_id=body.device_id,
            )
        except ApiError as exc:
            if exc.code != "no_time":
                raise
            no_time = exc
    if no_time is not None:
        raise no_time
    return {
        "session_id": result.session_id,
        "remaining_seconds": result.remaining_seconds,
        "heartbeat_seconds": result.heartbeat_seconds,
        "time_mode": result.time_mode,
    }


@router.post("/sessions/{session_id}/heartbeat")
def heartbeat(
    session_id: str,
    body: HeartbeatRequest,
    request: Request,
    _: None = Depends(require_mod_token),
) -> dict:
    with request.app.state.db.transaction() as conn:
        result = heartbeat_session(
            conn,
            request.app.state.settings,
            session_id,
            body.luanti_name,
            request.app.state.clock(),
            device_id=body.device_id,
            reported_elapsed_seconds=body.reported_elapsed_seconds,
        )
    return {
        "remaining_seconds": result.remaining_seconds,
        "stop": result.stop,
        "time_mode": result.time_mode,
    }


@router.post("/sessions/{session_id}/end")
def end(
    session_id: str,
    body: EndSessionRequest,
    request: Request,
    _: None = Depends(require_mod_token),
) -> dict:
    with request.app.state.db.transaction() as conn:
        result = end_session(
            conn,
            request.app.state.settings,
            session_id,
            body.luanti_name,
            body.reported_elapsed_seconds,
            request.app.state.clock(),
            device_id=body.device_id,
        )
    return {
        "remaining_seconds": result.remaining_seconds,
        "charged_seconds": result.charged_seconds,
    }
