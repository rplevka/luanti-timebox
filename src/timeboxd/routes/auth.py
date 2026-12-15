from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request

from ..auth import Principal, require_user
from ..errors import ApiError
from ..passwords import verify_password
from ..schemas import LoginRequest
from ..users import (
    create_session,
    delete_session,
    mark_user_login,
    normalize_username,
    user_by_username,
    valid_username,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _view(principal: Principal) -> dict:
    return {
        "username": principal.username,
        "display_name": principal.display_name,
        "role": principal.role,
        "auth_type": principal.auth_type,
        "expires_at": principal.expires_at,
    }


@router.post("/login")
def login(body: LoginRequest, request: Request) -> dict:
    admin_key = (body.admin_key or "").strip()
    username_input = (body.username or "").strip()
    password = body.password or ""
    has_admin = bool(admin_key)
    has_user = bool(username_input) or bool(password)
    if has_admin and has_user:
        raise ApiError(
            400,
            "validation_error",
            message="Provide either an admin key or a username and password.",
        )
    if not has_admin and not has_user:
        raise ApiError(
            400,
            "validation_error",
            message="Admin key or username and password required.",
        )

    now = request.app.state.clock()
    with request.app.state.db.transaction() as conn:
        if has_admin:
            if not secrets.compare_digest(
                admin_key, request.app.state.settings.admin_token
            ):
                raise ApiError(
                    401, "invalid_credentials", message="Invalid credentials."
                )
            token, expires_at = create_session(
                conn, None, "admin", "admin key", now
            )
            principal = Principal(
                "admin", "Admin key", "admin", "admin_key", expires_at
            )
            return {"token": token, "user": _view(principal)}

        username = normalize_username(username_input)
        if not valid_username(username) or not password:
            raise ApiError(
                401,
                "invalid_credentials",
                message="Invalid username or password.",
            )
        user = user_by_username(conn, username)
        if user is None or not verify_password(user["password_hash"], password):
            raise ApiError(
                401,
                "invalid_credentials",
                message="Invalid username or password.",
            )
        mark_user_login(conn, user["id"], now)
        token, expires_at = create_session(
            conn, user["id"], user["role"], "web", now
        )
        principal = Principal(
            user["username"],
            user["display_name"],
            user["role"],
            "password",
            expires_at,
        )
        return {"token": token, "user": _view(principal)}


@router.get("/me")
def current_user(principal: Principal = Depends(require_user)) -> dict:
    return {"user": _view(principal)}


@router.post("/logout")
def logout(
    request: Request, principal: Principal = Depends(require_user)
) -> dict:
    token = getattr(request.state, "auth_token", "")
    if token and not secrets.compare_digest(
        token, request.app.state.settings.admin_token
    ):
        with request.app.state.db.transaction() as conn:
            delete_session(conn, token)
    return {"status": "logged_out"}
