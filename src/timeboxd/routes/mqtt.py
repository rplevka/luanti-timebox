from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_admin_token
from ..errors import ApiError
from ..mqtt import (
    DEFAULT_BASE_TOPIC,
    DEFAULT_DISCOVERY_PREFIX,
    MqttSettings,
    load_settings,
    save_settings,
    valid_topic_part,
    valid_topic_path,
)
from ..schemas import MqttSettingsRequest
from ..settings_cipher import SettingsCipher

router = APIRouter(
    prefix="/api/admin",
    tags=["mqtt"],
    dependencies=[Depends(require_admin_token)],
)


def _settings_view(settings: MqttSettings, password_set: bool) -> dict:
    return {
        "enabled": settings.enabled,
        "host": settings.host,
        "port": settings.port,
        "username": settings.username,
        "password_set": password_set,
        "tls": settings.tls,
        "discovery_enabled": settings.discovery_enabled,
        "discovery_prefix": settings.discovery_prefix,
        "base_topic": settings.base_topic,
        "client_id": settings.client_id,
    }


def _status(request: Request) -> dict:
    manager = getattr(request.app.state, "mqtt", None)
    if manager is None:
        return {
            "connected": False,
            "last_error": None,
            "last_connected_at": None,
        }
    return manager.status()


def _validate(body: MqttSettingsRequest) -> MqttSettings:
    host = body.host.strip()
    username = body.username.strip()
    discovery_prefix = body.discovery_prefix.strip().strip("/")
    base_topic = body.base_topic.strip().strip("/")
    client_id = body.client_id.strip()

    if (
        not host
        or any(char in host for char in "/ \t\r\n")
        or "://" in host
    ):
        raise ApiError(
            422,
            "validation_error",
            message="MQTT host must be a hostname or IP without a scheme.",
        )
    if body.port < 1 or body.port > 65535:
        raise ApiError(
            422,
            "validation_error",
            message="MQTT port must be between 1 and 65535.",
        )
    if len(username) > 256:
        raise ApiError(
            422,
            "validation_error",
            message="MQTT username is too long.",
        )
    if len(client_id) > 64 or not valid_topic_part(client_id):
        raise ApiError(
            422,
            "validation_error",
            message="MQTT client ID may contain only letters, numbers, underscore and hyphen.",
        )
    if not valid_topic_path(discovery_prefix) or not valid_topic_path(base_topic):
        raise ApiError(
            422,
            "validation_error",
            message="MQTT topics may contain only letters, numbers, underscore, hyphen and slashes.",
        )
    return MqttSettings(
        enabled=body.enabled,
        host=host,
        port=body.port,
        username=username,
        tls=body.tls,
        discovery_enabled=body.discovery_enabled,
        discovery_prefix=discovery_prefix or DEFAULT_DISCOVERY_PREFIX,
        base_topic=base_topic or DEFAULT_BASE_TOPIC,
        client_id=client_id,
    )


@router.get("/mqtt")
def get_mqtt(request: Request) -> dict:
    with request.app.state.db.read() as conn:
        settings, ciphertext = load_settings(conn)
    return {
        "settings": _settings_view(settings, bool(ciphertext)),
        "status": _status(request),
    }


@router.put("/mqtt")
def put_mqtt(body: MqttSettingsRequest, request: Request) -> dict:
    settings = _validate(body)
    now = request.app.state.clock()
    cipher = SettingsCipher(request.app.state.settings.admin_token)
    with request.app.state.db.transaction() as conn:
        settings_row, ciphertext = load_settings(conn)
        if body.password is not None:
            if len(body.password) > 512:
                raise ApiError(
                    422,
                    "validation_error",
                    message="MQTT password is too long.",
                )
            if body.password == "":
                ciphertext = None
            else:
                ciphertext = cipher.encrypt(body.password)
        password = ""
        if settings.enabled and ciphertext:
            try:
                password = cipher.decrypt(ciphertext)
            except ValueError as exc:
                raise ApiError(
                    400,
                    "invalid_mqtt_password",
                    message="Could not decrypt the stored MQTT password; re-enter it.",
                ) from exc
        save_settings(conn, settings, ciphertext, now)

    manager = getattr(request.app.state, "mqtt", None)
    if manager is not None:
        manager.configure(settings, password)
    return {
        "settings": _settings_view(settings, bool(ciphertext)),
        "status": _status(request),
    }
