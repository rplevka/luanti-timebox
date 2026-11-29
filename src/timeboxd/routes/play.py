from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_mod_token
from ..schemas import EndSessionRequest, HeartbeatRequest, StartSessionRequest
from ..sessions import end_session, heartbeat_session, start_session

router = APIRouter(prefix="/v1/play", tags=["play"])


@router.post("/sessions", status_code=201)
def start(
    body: StartSessionRequest,
    request: Request,
    _: None = Depends(require_mod_token),
) -> dict:
    with request.app.state.db.transaction() as conn:
        result = start_session(
            conn,
            request.app.state.settings,
            body.luanti_name,
            body.client_id,
            body.world_name,
            request.app.state.clock(),
        )
    return {
        "session_id": result.session_id,
        "remaining_seconds": result.remaining_seconds,
        "heartbeat_seconds": result.heartbeat_seconds,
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
        )
    return {"remaining_seconds": result.remaining_seconds, "stop": result.stop}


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
        )
    return {
        "remaining_seconds": result.remaining_seconds,
        "charged_seconds": result.charged_seconds,
    }
