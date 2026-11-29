def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_kid(client, settings):
    client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"},
    )


def test_credit_token_can_credit_but_not_adjust(client, settings):
    _create_kid(client, settings)
    r = client.post(
        "/v1/kids/kid1/credits",
        headers=auth(settings.credit_token),
        json={"seconds": 600, "reason": "test", "idempotency_key": "c1"},
    )
    assert r.status_code == 200
    assert r.json()["balance_seconds"] == 600
    r = client.post(
        "/v1/kids/kid1/adjustments",
        headers=auth(settings.credit_token),
        json={"seconds": -60, "reason": "fix", "idempotency_key": "a1"},
    )
    assert r.status_code == 401


def test_credit_and_adjustment_are_idempotent(client, settings):
    _create_kid(client, settings)
    body = {"seconds": 600, "reason": "test", "idempotency_key": "c1"}
    first = client.post(
        "/v1/kids/kid1/credits", headers=auth(settings.admin_token), json=body
    )
    second = client.post(
        "/v1/kids/kid1/credits", headers=auth(settings.admin_token), json=body
    )
    assert first.json() == second.json()

    adjust = {"seconds": -60, "reason": "fix", "idempotency_key": "a1"}
    first = client.post(
        "/v1/kids/kid1/adjustments",
        headers=auth(settings.admin_token),
        json=adjust,
    )
    second = client.post(
        "/v1/kids/kid1/adjustments",
        headers=auth(settings.admin_token),
        json=adjust,
    )
    assert first.json() == second.json()
    assert first.json()["balance_seconds"] == 540


def test_credit_unknown_kid_returns_404(client, settings):
    r = client.post(
        "/v1/kids/nope/credits",
        headers=auth(settings.admin_token),
        json={"seconds": 60, "reason": "test", "idempotency_key": "c1"},
    )
    assert r.status_code == 404
    assert r.json() == {"error": "not_found"}


def test_credit_requires_positive_seconds(client, settings):
    _create_kid(client, settings)
    r = client.post(
        "/v1/kids/kid1/credits",
        headers=auth(settings.admin_token),
        json={"seconds": 0, "reason": "test", "idempotency_key": "c1"},
    )
    assert r.status_code == 422
    assert r.json() == {"error": "validation_error"}


def test_adjustment_requires_nonzero_seconds(client, settings):
    _create_kid(client, settings)
    r = client.post(
        "/v1/kids/kid1/adjustments",
        headers=auth(settings.admin_token),
        json={"seconds": 0, "reason": "test", "idempotency_key": "a1"},
    )
    assert r.status_code == 422
    assert r.json() == {"error": "validation_error"}
