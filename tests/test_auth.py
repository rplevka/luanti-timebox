def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_invalid_bearer_token_returns_401(client, settings):
    resp = client.post(
        "/v1/play/sessions",
        headers=auth("wrong"),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert resp.status_code == 401
    assert resp.json() == {"error": "invalid_token"}


def test_admin_token_is_not_a_mod_token(client, settings, kid):
    resp = client.post(
        "/v1/play/sessions",
        headers=auth(settings.admin_token),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert resp.status_code == 401
    assert resp.json() == {"error": "invalid_token"}
