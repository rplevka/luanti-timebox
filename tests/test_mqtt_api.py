from __future__ import annotations

from fastapi.testclient import TestClient

from timeboxd.app import create_app
from timeboxd.settings_cipher import SettingsCipher


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FakeManager:
    def __init__(self) -> None:
        self.configured = None
        self.status_data = {
            "connected": True,
            "last_error": None,
            "last_connected_at": 123,
        }

    def configure(self, settings, password):
        self.configured = (settings, password)

    def status(self):
        return self.status_data


def test_mqtt_settings_defaults_and_auth(client, settings):
    assert client.get("/api/admin/mqtt").status_code == 401
    response = client.get("/api/admin/mqtt", headers=auth(settings.admin_token))
    assert response.status_code == 200
    body = response.json()
    assert body["settings"] == {
        "enabled": False,
        "host": "localhost",
        "port": 1883,
        "username": "",
        "password_set": False,
        "tls": False,
        "discovery_enabled": True,
        "discovery_prefix": "homeassistant",
        "base_topic": "luanti-timebox",
        "client_id": "",
    }
    assert body["status"] == {
        "connected": False,
        "last_error": None,
        "last_connected_at": None,
    }


def test_mqtt_password_is_encrypted_and_preserved(client, settings, db):
    body = {
        "enabled": True,
        "host": "broker.local",
        "port": 1883,
        "username": "ha",
        "password": "broker-secret",
        "tls": False,
        "discovery_enabled": True,
        "discovery_prefix": "homeassistant",
        "base_topic": "luanti-timebox",
        "client_id": "",
    }
    response = client.put(
        "/api/admin/mqtt", headers=auth(settings.admin_token), json=body
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["settings"]["password_set"] is True
    assert "password" not in payload["settings"]
    with db.read() as conn:
        ciphertext = conn.execute(
            "SELECT password_ciphertext FROM mqtt_settings WHERE id=1"
        ).fetchone()[0]
    assert ciphertext and ciphertext != "broker-secret"
    assert SettingsCipher(settings.admin_token).decrypt(ciphertext) == "broker-secret"

    keep = dict(body)
    keep.pop("password")
    response = client.put(
        "/api/admin/mqtt", headers=auth(settings.admin_token), json=keep
    )
    assert response.json()["settings"]["password_set"] is True
    assert SettingsCipher(settings.admin_token).decrypt(ciphertext) == "broker-secret"

    clear = dict(keep, password="")
    response = client.put(
        "/api/admin/mqtt", headers=auth(settings.admin_token), json=clear
    )
    assert response.json()["settings"]["password_set"] is False


def test_mqtt_validation(client, settings):
    base = {
        "enabled": True,
        "host": "broker.local",
        "port": 1883,
        "username": "",
        "tls": False,
        "discovery_enabled": True,
        "discovery_prefix": "homeassistant",
        "base_topic": "luanti-timebox",
        "client_id": "",
    }
    headers = auth(settings.admin_token)
    for body in (
        dict(base, host="http://broker.local"),
        dict(base, host="broker local"),
        dict(base, port=70000),
        dict(base, discovery_prefix="home assistant"),
        dict(base, base_topic="bad topic"),
        dict(base, client_id="bad client"),
        dict(base, password="x" * 513),
    ):
        response = client.put("/api/admin/mqtt", headers=headers, json=body)
        assert response.status_code == 422, body
        assert response.json()["error"] == "validation_error"


def test_mqtt_settings_configure_manager(settings, db, clock):
    fake = FakeManager()
    app = create_app(
        settings=settings,
        db=db,
        clock=clock,
        start_reaper=False,
        mqtt_manager=fake,
        start_mqtt=False,
    )
    with TestClient(app) as client:
        body = {
            "enabled": True,
            "host": "broker.local",
            "port": 1884,
            "username": "ha",
            "password": "secret",
            "tls": True,
            "discovery_enabled": True,
            "discovery_prefix": "homeassistant",
            "base_topic": "luanti-timebox",
            "client_id": "timebox-client",
        }
        response = client.put(
            "/api/admin/mqtt", headers=auth(settings.admin_token), json=body
        )
        assert response.status_code == 200
        assert response.json()["status"]["connected"] is True
        assert fake.configured is not None
        configured_settings, configured_password = fake.configured
        assert configured_settings.port == 1884
        assert configured_settings.tls is True
        assert configured_password == "secret"
        fetched = client.get(
            "/api/admin/mqtt", headers=auth(settings.admin_token)
        )
        assert fetched.json()["status"]["connected"] is True
