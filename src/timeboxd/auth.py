from __future__ import annotations

import secrets
from dataclasses import dataclass

from fastapi import Header, Request

from .errors import ApiError
from .users import session_by_token


@dataclass(frozen=True)
class Principal:
    username: str
    display_name: str
    role: str
    auth_type: str
    expires_at: int | None = None


def _extract(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "invalid_token")
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise ApiError(401, "invalid_token")
    return token


def _matches(token: str, expected: str) -> bool:
    return bool(expected) and secrets.compare_digest(token, expected)


def _session_principal(request: Request, token: str) -> Principal | None:
    now = request.app.state.clock()
    with request.app.state.db.read() as conn:
        row = session_by_token(conn, token, now)
    if row is None:
        return None
    expires_at = int(row["expires_at"])
    if row["user_id"] is None:
        return Principal(
            "admin", "Admin key", "admin", "admin_key", expires_at
        )
    if row["username"] is None or row["display_name"] is None:
        return None
    return Principal(
        str(row["username"]),
        str(row["display_name"]),
        str(row["role"]),
        "password",
        expires_at,
    )


def _authenticate(request: Request, authorization: str | None) -> tuple[Principal, str]:
    token = _extract(authorization)
    if _matches(token, request.app.state.settings.admin_token):
        return (
            Principal("admin", "Admin key", "admin", "admin_key", None),
            token,
        )
    principal = _session_principal(request, token)
    if principal is None:
        raise ApiError(401, "invalid_token")
    return principal, token


def require_mod_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    token = _extract(authorization)
    if not _matches(token, request.app.state.settings.mod_token):
        raise ApiError(401, "invalid_token")


def require_user(
    request: Request, authorization: str | None = Header(default=None)
) -> Principal:
    principal, token = _authenticate(request, authorization)
    request.state.principal = principal
    request.state.auth_token = token
    return principal


def require_admin_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    principal, token = _authenticate(request, authorization)
    request.state.principal = principal
    request.state.auth_token = token
    if principal.role != "admin":
        raise ApiError(403, "admin_required")


def require_credit_or_admin(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    token = _extract(authorization)
    settings = request.app.state.settings
    if _matches(token, settings.admin_token):
        return
    if settings.credit_token and _matches(token, settings.credit_token):
        return
    principal = _session_principal(request, token)
    if principal is None:
        raise ApiError(401, "invalid_token")
    if principal.role != "admin":
        raise ApiError(403, "admin_required")
    request.state.principal = principal
    request.state.auth_token = token
