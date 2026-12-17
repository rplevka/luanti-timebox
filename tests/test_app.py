def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_admin_page_is_served(client):
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "Timebox" in resp.text
    assert "Username &amp; password" in resp.text
    assert "Admin key" in resp.text
    assert "MQTT / Home Assistant" in resp.text


def test_login_wallpaper_is_served(client):
    resp = client.get("/static/login-wallpaper.svg")
    assert resp.status_code == 200
    assert "svg" in resp.text


def test_root_redirects_to_admin(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert resp.headers["location"] == "/admin"


def test_health_requires_admin_token(client, settings):
    assert client.get("/v1/admin/health").status_code == 401
    resp = client.get("/v1/admin/health", headers=auth(settings.admin_token))
    assert resp.json() == {"status": "ok"}


def test_admin_page_has_session_and_rename_controls(client):
    text = client.get("/admin").text
    assert "active=true" in text
    assert "Rename" in text
    assert "mqtt-form" in text
    assert "play-settings-form" in text
    assert "Real time" in text
    assert "In-game time" in text
    assert "create-user-form" in text
    assert "profile-logout" in text

