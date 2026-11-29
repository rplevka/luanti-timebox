from __future__ import annotations

import secrets

from fastapi import Header, Request

from .errors import ApiError


def _extract(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "invalid_token")
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise ApiError(401, "invalid_token")
    return token


def _matches(token: str, expected: str) -> bool:
    return bool(expected) and secrets.compare_digest(token, expected)


def require_mod_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    token = _extract(authorization)
    if not _matches(token, request.app.state.settings.mod_token):
        raise ApiError(401, "invalid_token")


def require_admin_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    token = _extract(authorization)
    if not _matches(token, request.app.state.settings.admin_token):
        raise ApiError(401, "invalid_token")


def require_credit_or_admin(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    token = _extract(authorization)
    settings = request.app.state.settings
    if _matches(token, settings.admin_token):
        return
    if settings.credit_token and _matches(token, settings.credit_token):
        return
    raise ApiError(401, "invalid_token")
