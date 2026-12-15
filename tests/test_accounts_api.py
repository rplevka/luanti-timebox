from __future__ import annotations


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_user(client, settings, username="viewer", password="correct horse battery", role="user"):
    return client.post(
        "/api/admin/users",
        headers=auth(settings.admin_token),
        json={
            "username": username,
            "display_name": username.title(),
            "password": password,
            "role": role,
        },
    )


def test_admin_key_login_and_me(client, settings):
    login = client.post("/api/auth/login", json={"admin_key": settings.admin_token})
    assert login.status_code == 200
    body = login.json()
    assert body["token"]
    assert body["user"] == {
        "username": "admin",
        "display_name": "Admin key",
        "role": "admin",
        "auth_type": "admin_key",
        "expires_at": 1000 + 86400,
    }
    me = client.get("/api/auth/me", headers=auth(body["token"]))
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "admin"
    kids = client.get("/v1/admin/kids", headers=auth(body["token"]))
    assert kids.status_code == 200


def test_password_user_login_and_role_limits(client, settings, kid):
    created = create_user(client, settings)
    assert created.status_code == 201
    user = created.json()["user"]
    assert "password_hash" not in user
    assert user["username"] == "viewer"
    assert user["role"] == "user"

    login = client.post(
        "/api/auth/login",
        json={"username": "VIEWER", "password": "correct horse battery"},
    )
    assert login.status_code == 200
    body = login.json()
    token = body["token"]
    assert body["user"]["username"] == "viewer"
    assert body["user"]["role"] == "user"
    assert body["user"]["auth_type"] == "password"

    me = client.get("/api/auth/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "viewer"

    assert client.get("/v1/admin/kids", headers=auth(token)).status_code == 200
    assert (
        client.post(
            "/v1/admin/kids",
            headers=auth(token),
            json={"id": "kid2", "display_name": "Kid Two"},
        ).status_code
        == 403
    )
    assert client.get("/api/admin/users", headers=auth(token)).status_code == 403
    assert client.get("/api/admin/mqtt", headers=auth(token)).status_code == 403
    assert (
        client.post(
            "/v1/kids/kid1/credits",
            headers=auth(token),
            json={"seconds": 60, "reason": "test", "idempotency_key": "x"},
        ).status_code
        == 403
    )


def test_wrong_password_and_duplicate_username(client, settings):
    create_user(client, settings)
    wrong = client.post(
        "/api/auth/login",
        json={"username": "viewer", "password": "wrong password"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"] == "invalid_credentials"
    duplicate = create_user(client, settings)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"] == "username_exists"


def test_user_validation(client, settings):
    short = client.post(
        "/api/admin/users",
        headers=auth(settings.admin_token),
        json={"username": "ab", "password": "correct horse battery"},
    )
    assert short.status_code == 422
    weak = client.post(
        "/api/admin/users",
        headers=auth(settings.admin_token),
        json={"username": "viewer", "password": "short"},
    )
    assert weak.status_code == 422
    bad_role = create_user(client, settings, role="owner")
    assert bad_role.status_code == 422


def test_session_expiry_and_logout(client, settings, clock):
    create_user(client, settings)
    login = client.post(
        "/api/auth/login",
        json={"username": "viewer", "password": "correct horse battery"},
    ).json()
    token = login["token"]
    clock.advance(86401)
    me = client.get("/api/auth/me", headers=auth(token))
    assert me.status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"username": "viewer", "password": "correct horse battery"},
    ).json()
    token = login["token"]
    logout = client.post("/api/auth/logout", headers=auth(token))
    assert logout.status_code == 200
    assert logout.json() == {"status": "logged_out"}
    assert client.get("/api/auth/me", headers=auth(token)).status_code == 401


def test_admin_key_remains_bootstrap_and_users_list(client, settings):
    assert client.get("/v1/admin/kids", headers=auth(settings.admin_token)).status_code == 200
    assert client.get("/api/admin/users", headers=auth(settings.admin_token)).json() == {"users": []}
    create_user(client, settings)
    users = client.get("/api/admin/users", headers=auth(settings.admin_token)).json()["users"]
    assert [user["username"] for user in users] == ["viewer"]
    assert "password_hash" not in users[0]
