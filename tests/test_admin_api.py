def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_create_kid_with_name_and_add_second_name(client, settings):
    r = client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={
            "id": "kid1",
            "display_name": "Kid One",
            "luanti_name": "kid1_game_a",
        },
    )
    assert r.status_code == 201
    r = client.post(
        "/v1/admin/kids/kid1/names",
        headers=auth(settings.admin_token),
        json={"luanti_name": "kid1_game_b"},
    )
    assert r.status_code == 200
    r = client.get("/v1/admin/kids", headers=auth(settings.admin_token))
    kid = r.json()[0]
    assert {n["luanti_name"] for n in kid["names"]} == {
        "kid1_game_a",
        "kid1_game_b",
    }


def test_duplicate_name_returns_409(client, settings):
    client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"},
    )
    r = client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "kid2", "display_name": "Kid Two", "luanti_name": "kid1"},
    )
    assert r.status_code == 409
    assert r.json() == {"error": "name_exists"}


def test_patch_kid_active_and_ledger_endpoint(client, settings):
    client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"},
    )
    client.post(
        "/v1/kids/kid1/credits",
        headers=auth(settings.admin_token),
        json={"seconds": 600, "reason": "test", "idempotency_key": "c1"},
    )
    r = client.get(
        "/v1/admin/kids/kid1/ledger?limit=10",
        headers=auth(settings.admin_token),
    )
    assert r.status_code == 200
    assert r.json()[0]["delta_seconds"] == 600
    r = client.patch(
        "/v1/admin/kids/kid1",
        headers=auth(settings.admin_token),
        json={"display_name": "Renamed", "active": False},
    )
    assert r.status_code == 200
    assert r.json()["active"] is False


def test_remove_name(client, settings):
    client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "kid1", "display_name": "Kid One", "luanti_name": "kid1"},
    )
    r = client.delete(
        "/v1/admin/kids/kid1/names/kid1", headers=auth(settings.admin_token)
    )
    assert r.status_code == 200
    r = client.get("/v1/admin/kids", headers=auth(settings.admin_token))
    assert r.json()[0]["names"] == []


def test_create_kid_rejects_bad_id(client, settings):
    r = client.post(
        "/v1/admin/kids",
        headers=auth(settings.admin_token),
        json={"id": "Bad ID!", "display_name": "Kid One"},
    )
    assert r.status_code == 422
    assert r.json() == {"error": "validation_error"}


def test_list_active_sessions(client, settings, started):
    r = client.get(
        "/v1/admin/sessions?active=true", headers=auth(settings.admin_token)
    )
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert r.json()[0]["id"] == started["session_id"]
