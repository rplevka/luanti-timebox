from __future__ import annotations


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_play_settings_default_is_real_and_admin_only(client, settings):
    assert client.get("/api/admin/play-settings").status_code == 401
    response = client.get(
        "/api/admin/play-settings", headers=auth(settings.admin_token)
    )
    assert response.status_code == 200
    assert response.json() == {"time_mode": "real"}
    viewer = client.post(
        "/api/admin/users",
        headers=auth(settings.admin_token),
        json={
            "username": "viewer",
            "password": "correct horse battery",
            "role": "user",
        },
    )
    assert viewer.status_code == 201
    token = client.post(
        "/api/auth/login",
        json={"username": "viewer", "password": "correct horse battery"},
    ).json()["token"]
    assert (
        client.get("/api/admin/play-settings", headers=auth(token)).status_code
        == 403
    )
    assert (
        client.put(
            "/api/admin/play-settings",
            headers=auth(token),
            json={"time_mode": "game"},
        ).status_code
        == 403
    )


def test_play_settings_update_validates_and_persists(client, settings):
    headers = auth(settings.admin_token)
    invalid = client.put(
        "/api/admin/play-settings", headers=headers, json={"time_mode": "turbo"}
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"] == "validation_error"

    updated = client.put(
        "/api/admin/play-settings", headers=headers, json={"time_mode": "game"}
    )
    assert updated.status_code == 200
    assert updated.json() == {"time_mode": "game"}
    fetched = client.get("/api/admin/play-settings", headers=headers)
    assert fetched.json() == {"time_mode": "game"}

    reset = client.put(
        "/api/admin/play-settings", headers=headers, json={"time_mode": "real"}
    )
    assert reset.status_code == 200
    assert reset.json() == {"time_mode": "real"}
