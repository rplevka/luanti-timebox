from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Request

from ..auth import require_admin_token
from ..errors import ApiError
from ..schemas import CreateUserRequest
from ..users import (
    create_user,
    list_users,
    normalize_username,
    user_payload,
    valid_role,
    valid_username,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["users"],
    dependencies=[Depends(require_admin_token)],
)


@router.get("/users")
def get_users(request: Request) -> dict:
    with request.app.state.db.read() as conn:
        users = list_users(conn)
    return {"users": [user_payload(user) for user in users]}


@router.post("/users", status_code=201)
def post_user(body: CreateUserRequest, request: Request) -> dict:
    username = normalize_username(body.username)
    if not valid_username(username):
        raise ApiError(
            422,
            "validation_error",
            message="Username must be 3 to 64 characters using letters, numbers, dot, underscore or hyphen.",
        )
    display_name = (body.display_name or "").strip() or username
    if len(display_name) > 120:
        raise ApiError(
            422,
            "validation_error",
            message="Display name must be at most 120 characters.",
        )
    if len(body.password) < 10 or len(body.password) > 256:
        raise ApiError(
            422,
            "validation_error",
            message="Password must contain 10 to 256 characters.",
        )
    role = (body.role or "").strip() or "user"
    if not valid_role(role):
        raise ApiError(
            422,
            "validation_error",
            message="Role must be admin or user.",
        )
    now = request.app.state.clock()
    with request.app.state.db.transaction() as conn:
        try:
            user = create_user(
                conn, username, display_name, body.password, role, now
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                409, "username_exists", message="Username already exists."
            ) from exc
    return {"user": user_payload(user)}
