from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_admin_token, require_credit_or_admin
from ..errors import ApiError
from ..ledger import adjust, credit
from ..schemas import AdjustmentRequest, CreditRequest

router = APIRouter(tags=["credits"])


@router.post("/v1/kids/{kid_id}/credits")
def add_credit(
    kid_id: str,
    body: CreditRequest,
    request: Request,
    _: None = Depends(require_credit_or_admin),
) -> dict:
    with request.app.state.db.transaction() as conn:
        try:
            ledger_id, balance = credit(
                conn,
                kid_id,
                body.seconds,
                body.reason,
                body.idempotency_key,
                request.app.state.clock(),
            )
        except ValueError as exc:
            raise ApiError(404, "not_found") from exc
    return {"balance_seconds": balance, "ledger_id": ledger_id}


@router.post("/v1/kids/{kid_id}/adjustments")
def add_adjustment(
    kid_id: str,
    body: AdjustmentRequest,
    request: Request,
    _: None = Depends(require_admin_token),
) -> dict:
    if body.seconds == 0:
        raise ApiError(422, "validation_error")
    with request.app.state.db.transaction() as conn:
        try:
            ledger_id, balance = adjust(
                conn,
                kid_id,
                body.seconds,
                body.reason,
                body.idempotency_key,
                request.app.state.clock(),
            )
        except ValueError as exc:
            raise ApiError(404, "not_found") from exc
    return {"balance_seconds": balance, "ledger_id": ledger_id}
