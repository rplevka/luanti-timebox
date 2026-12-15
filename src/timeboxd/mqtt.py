from __future__ import annotations

import json
import logging
import math
import re
import secrets
import threading
import uuid
from dataclasses import dataclass
from typing import Any, Callable

import paho.mqtt.client as mqtt

from .db import Database
from .ledger import adjust, credit, get_balance
from .settings_cipher import SettingsCipher

logger = logging.getLogger(__name__)

DEFAULT_BASE_TOPIC = "luanti-timebox"
DEFAULT_DISCOVERY_PREFIX = "homeassistant"
MAX_BALANCE_MINUTES = 1440
TOPIC_PART_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class MqttSettings:
    enabled: bool = False
    host: str = "localhost"
    port: int = 1883
    username: str = ""
    tls: bool = False
    discovery_enabled: bool = True
    discovery_prefix: str = DEFAULT_DISCOVERY_PREFIX
    base_topic: str = DEFAULT_BASE_TOPIC
    client_id: str = ""


def normalize_topic_part(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", (value or "").strip()).strip("_")
    if not cleaned:
        cleaned = fallback
    return cleaned[:64]


def normalize_base_topic(value: str) -> str:
    raw = (value or "").strip().strip("/")
    if not raw:
        return DEFAULT_BASE_TOPIC
    parts = [part for part in raw.split("/") if part]
    if not parts:
        return DEFAULT_BASE_TOPIC
    return "/".join(
        normalize_topic_part(part, DEFAULT_BASE_TOPIC) for part in parts
    )


def normalize_discovery_prefix(value: str) -> str:
    raw = (value or "").strip().strip("/")
    if not raw:
        return DEFAULT_DISCOVERY_PREFIX
    parts = [part for part in raw.split("/") if part]
    if not parts:
        return DEFAULT_DISCOVERY_PREFIX
    return "/".join(
        normalize_topic_part(part, DEFAULT_DISCOVERY_PREFIX) for part in parts
    )


def valid_topic_part(value: str) -> bool:
    return value == "" or bool(TOPIC_PART_RE.fullmatch(value))


def valid_topic_path(value: str) -> bool:
    return value == "" or all(
        valid_topic_part(part) for part in value.split("/")
    )


def topics_for(settings: MqttSettings, kid_id: str) -> dict[str, str]:
    base_root = normalize_base_topic(settings.base_topic)
    base = f"{base_root}/kids/{kid_id}"
    return {
        "base": base,
        "state": base + "/state",
        "balance_set": base + "/balance/set",
        "add": base + "/add",
        "subtract": base + "/subtract",
        "availability": base_root + "/status",
        "discovery": normalize_discovery_prefix(settings.discovery_prefix),
    }


def state_payload(kid: dict, playing: bool, now: int) -> dict:
    balance_seconds = int(kid["balance_seconds"])
    return {
        "id": kid["id"],
        "name": kid["display_name"],
        "balance_seconds": balance_seconds,
        "balance_minutes": round(balance_seconds / 60, 2),
        "active": bool(kid["active"]),
        "playing": bool(playing),
        "updated_at": int(now),
    }


def discovery_messages(
    settings: MqttSettings, kid: dict
) -> dict[str, str]:
    topics = topics_for(settings, kid["id"])
    device_key = f"luanti_timebox_{kid['id']}"
    device = {
        "identifiers": [device_key],
        "name": f"Timebox - {kid['display_name']}",
        "manufacturer": "Luanti Timebox",
        "model": "Playtime budget",
    }
    common = {
        "device": device,
        "availability_topic": topics["availability"],
        "payload_available": "online",
        "payload_not_available": "offline",
    }
    messages: dict[str, str] = {}

    def add(component: str, object_id: str, payload: dict) -> None:
        config = dict(payload)
        config["unique_id"] = f"{device_key}_{object_id}"
        config.update(common)
        topic = (
            f"{topics['discovery']}/{component}/"
            f"{device_key}_{object_id}/config"
        )
        messages[topic] = json.dumps(config, separators=(",", ":"))

    add(
        "sensor",
        "balance",
        {
            "name": "Balance",
            "state_topic": topics["state"],
            "value_template": "{{ value_json.balance_minutes }}",
            "unit_of_measurement": "min",
            "state_class": "measurement",
            "icon": "mdi:timer-outline",
        },
    )
    add(
        "number",
        "balance_set",
        {
            "name": "Set balance",
            "state_topic": topics["state"],
            "value_template": "{{ value_json.balance_minutes }}",
            "command_topic": topics["balance_set"],
            "min": 0,
            "max": MAX_BALANCE_MINUTES,
            "step": 1,
            "mode": "box",
            "unit_of_measurement": "min",
            "icon": "mdi:timer-edit-outline",
        },
    )
    add(
        "binary_sensor",
        "playing",
        {
            "name": "Playing",
            "state_topic": topics["state"],
            "value_template": "{{ 'ON' if value_json.playing else 'OFF' }}",
            "icon": "mdi:play-circle-outline",
        },
    )
    for minutes in (5, 15):
        add(
            "button",
            f"add_{minutes}",
            {
                "name": f"Add {minutes} minutes",
                "command_topic": topics["add"],
                "payload_press": str(minutes),
                "icon": "mdi:plus-circle-outline",
            },
        )
        add(
            "button",
            f"subtract_{minutes}",
            {
                "name": f"Subtract {minutes} minutes",
                "command_topic": topics["subtract"],
                "payload_press": str(minutes),
                "icon": "mdi:minus-circle-outline",
            },
        )
    return messages


def parse_command_topic(
    settings: MqttSettings, topic: str
) -> tuple[str, str] | None:
    prefix = normalize_base_topic(settings.base_topic) + "/kids/"
    if not topic.startswith(prefix):
        return None
    remainder = topic[len(prefix) :]
    parts = remainder.split("/")
    if len(parts) < 2:
        return None
    kid_id = parts[0]
    kind = "/".join(parts[1:])
    if kind not in ("balance/set", "add", "subtract"):
        return None
    return kid_id, kind


def _parse_minutes(payload: str) -> float | None:
    try:
        value = float((payload or "").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def apply_command(
    conn: Any,
    settings: MqttSettings,
    topic: str,
    payload: str,
    now: int,
) -> str | None:
    parsed = parse_command_topic(settings, topic)
    if parsed is None:
        return None
    kid_id, kind = parsed
    if conn.execute("SELECT 1 FROM kids WHERE id = ?", (kid_id,)).fetchone() is None:
        return None
    minutes = _parse_minutes(payload)
    if minutes is None:
        return None
    key = f"mqtt-{kind.replace('/', '-')}-{uuid.uuid4().hex}"
    if kind == "balance/set":
        if minutes < 0:
            return None
        target = int(round(min(MAX_BALANCE_MINUTES, minutes) * 60))
        current = get_balance(conn, kid_id)
        delta = target - current
        if delta > 0:
            credit(conn, kid_id, delta, "home assistant set", key, now)
        elif delta < 0:
            adjust(conn, kid_id, delta, "home assistant set", key, now)
        return kid_id
    if minutes <= 0:
        return None
    seconds = int(round(min(MAX_BALANCE_MINUTES, minutes) * 60))
    if seconds <= 0:
        return None
    if kind == "add":
        credit(conn, kid_id, seconds, "home assistant add", key, now)
    elif kind == "subtract":
        adjust(conn, kid_id, -seconds, "home assistant subtract", key, now)
    else:
        return None
    return kid_id


def load_settings(conn: Any) -> tuple[MqttSettings, str | None]:
    row = conn.execute("SELECT * FROM mqtt_settings WHERE id = 1").fetchone()
    if row is None:
        return MqttSettings(), None
    return (
        MqttSettings(
            enabled=bool(row["enabled"]),
            host=str(row["host"]),
            port=int(row["port"]),
            username=str(row["username"]),
            tls=bool(row["tls"]),
            discovery_enabled=bool(row["discovery_enabled"]),
            discovery_prefix=str(row["discovery_prefix"]),
            base_topic=str(row["base_topic"]),
            client_id=str(row["client_id"]),
        ),
        row["password_ciphertext"],
    )


def save_settings(
    conn: Any,
    settings: MqttSettings,
    password_ciphertext: str | None,
    now: int,
) -> None:
    conn.execute(
        "UPDATE mqtt_settings SET enabled = ?, host = ?, port = ?, "
        "username = ?, password_ciphertext = ?, tls = ?, "
        "discovery_enabled = ?, discovery_prefix = ?, base_topic = ?, "
        "client_id = ?, updated_at = ? WHERE id = 1",
        (
            1 if settings.enabled else 0,
            settings.host,
            settings.port,
            settings.username,
            password_ciphertext,
            1 if settings.tls else 0,
            1 if settings.discovery_enabled else 0,
            settings.discovery_prefix,
            settings.base_topic,
            settings.client_id,
            now,
        ),
    )


def _reason_failed(reason_code: Any) -> bool:
    if reason_code is None:
        return False
    if hasattr(reason_code, "is_failure"):
        return bool(reason_code.is_failure)
    try:
        return int(reason_code) != 0
    except (TypeError, ValueError):
        return False


class MqttManager:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], int],
        cipher: SettingsCipher,
        poll_interval: float = 2.0,
        client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.db = db
        self.clock = clock
        self.cipher = cipher
        self.poll_interval = poll_interval
        self.client_factory = client_factory
        self._lock = threading.RLock()
        self._publish_lock = threading.Lock()
        self._client: Any = None
        self._settings = MqttSettings()
        self._password = ""
        self._connected = False
        self._last_error = ""
        self._last_connected_at: int | None = None
        self._discovered: dict[str, tuple] = {}
        self._state_cache: dict[str, str] = {}
        self._poll_stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._started = False

    def _make_client(self, client_id: str) -> Any:
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )
        return client

    def _load_from_db(self) -> tuple[MqttSettings, str, str | None]:
        with self.db.read() as conn:
            settings, ciphertext = load_settings(conn)
        if not ciphertext:
            return settings, "", None
        try:
            return settings, self.cipher.decrypt(ciphertext), None
        except ValueError as exc:
            return settings, "", str(exc)

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        settings, password, error = self._load_from_db()
        if error:
            with self._lock:
                self._settings = settings
                self._last_error = error
        else:
            self.configure(settings, password)
        self._poll_stop.clear()
        self._poll_thread = threading.Thread(
            target=self._poll_loop, name="timebox-mqtt", daemon=True
        )
        self._poll_thread.start()

    def stop(self) -> None:
        self._poll_stop.set()
        thread = self._poll_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        with self._lock:
            client = self._client
            self._client = None
            self._connected = False
        if client is not None:
            self._stop_client(client)

    def configure(self, settings: MqttSettings, password: str) -> None:
        with self._lock:
            old_client = self._client
            old_settings = self._settings
            self._settings = settings
            self._password = password
            self._connected = False
            self._last_error = ""
            self._discovered = {}
            self._state_cache = {}
            self._client = None

        if old_client is not None:
            if (
                old_settings.discovery_enabled
                and (
                    not settings.discovery_enabled
                    or old_settings.discovery_prefix != settings.discovery_prefix
                    or old_settings.base_topic != settings.base_topic
                )
            ):
                self._clear_discovery(old_client, old_settings)
            self._stop_client(old_client)

        if not settings.enabled:
            return
        if not settings.host or settings.port < 1 or settings.port > 65535:
            with self._lock:
                self._last_error = "invalid MQTT broker host or port"
            return

        client_id = settings.client_id.strip() or (
            "luanti-timebox-backend-" + secrets.token_hex(4)
        )
        try:
            client = (
                self.client_factory(client_id)
                if self.client_factory is not None
                else self._make_client(client_id)
            )
        except Exception as exc:  # pragma: no cover - defensive
            with self._lock:
                self._last_error = f"create MQTT client: {exc}"
            return

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        try:
            if settings.username or password:
                client.username_pw_set(settings.username, password or None)
            if settings.tls:
                client.tls_set()
            client.will_set(
                normalize_base_topic(settings.base_topic) + "/status",
                "offline",
                qos=1,
                retain=True,
            )
            client.reconnect_delay_set(1, 15)
            with self._lock:
                self._client = client
            client.connect_async(settings.host, settings.port, keepalive=30)
            client.loop_start()
        except Exception as exc:
            with self._lock:
                self._client = None
                self._last_error = f"connect MQTT: {exc}"
            self._stop_client(client)

    def _stop_client(self, client: Any) -> None:
        try:
            client.disconnect()
        except Exception:
            pass
        try:
            client.loop_stop()
        except Exception:
            pass

    def status(self) -> dict:
        with self._lock:
            return {
                "connected": self._connected,
                "last_error": self._last_error or None,
                "last_connected_at": self._last_connected_at,
            }

    def _on_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        with self._lock:
            if client is not self._client:
                return
            if _reason_failed(reason_code):
                self._connected = False
                self._last_error = f"connect failed: {reason_code}"
                return
            self._connected = True
            self._last_error = ""
            self._last_connected_at = self.clock()
            self._discovered = {}
            self._state_cache = {}
            settings = self._settings
        availability = normalize_base_topic(settings.base_topic) + "/status"
        client.publish(availability, "online", qos=1, retain=True)
        base = normalize_base_topic(settings.base_topic)
        client.subscribe(f"{base}/kids/+/balance/set", qos=1)
        client.subscribe(f"{base}/kids/+/add", qos=1)
        client.subscribe(f"{base}/kids/+/subtract", qos=1)
        self.publish_all(client)

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        with self._lock:
            if client is not self._client:
                return
            self._connected = False
            if _reason_failed(reason_code):
                self._last_error = f"disconnected: {reason_code}"

    def _on_message(
        self, client: Any, userdata: Any, message: Any
    ) -> None:
        with self._lock:
            if client is not self._client:
                return
            settings = self._settings
        try:
            payload = message.payload.decode("utf-8")
        except Exception:
            return
        try:
            with self.db.transaction() as conn:
                kid_id = apply_command(
                    conn, settings, message.topic, payload, self.clock()
                )
            if kid_id is not None:
                self.publish_all(client)
        except Exception:
            logger.exception("MQTT command failed: %s", message.topic)

    def _clear_discovery(self, client: Any, settings: MqttSettings) -> None:
        with self.db.read() as conn:
            kids = [dict(row) for row in conn.execute("SELECT * FROM kids")]
        for kid in kids:
            for topic in discovery_messages(settings, kid):
                try:
                    client.publish(topic, "", qos=1, retain=True)
                except Exception:
                    pass

    def _available(self, client: Any) -> bool:
        with self._lock:
            return client is self._client and self._connected

    def publish_all(self, client: Any | None = None) -> None:
        with self._lock:
            if not self._connected:
                return
            target = client or self._client
            settings = self._settings
            if target is None or not settings.enabled:
                return
        with self._publish_lock:
            with self.db.read() as conn:
                kids = [
                    dict(row)
                    for row in conn.execute(
                        "SELECT * FROM kids ORDER BY created_at, id"
                    ).fetchall()
                ]
                active = {
                    row["kid_id"]
                    for row in conn.execute(
                        "SELECT kid_id FROM sessions WHERE ended_at IS NULL"
                    ).fetchall()
                }
            now = self.clock()
            for kid in kids:
                kid_id = kid["id"]
                signature = (
                    kid["display_name"],
                    settings.discovery_prefix,
                    settings.base_topic,
                )
                if (
                    settings.discovery_enabled
                    and self._discovered.get(kid_id) != signature
                ):
                    for topic, payload in discovery_messages(
                        settings, kid
                    ).items():
                        target.publish(topic, payload, qos=1, retain=True)
                    self._discovered[kid_id] = signature
                state = state_payload(kid, kid_id in active, now)
                serialized = json.dumps(state, sort_keys=True)
                if self._state_cache.get(kid_id) != serialized:
                    target.publish(
                        topics_for(settings, kid_id)["state"],
                        serialized,
                        qos=1,
                        retain=True,
                    )
                    self._state_cache[kid_id] = serialized

    def _poll_loop(self) -> None:
        while not self._poll_stop.wait(self.poll_interval):
            try:
                self.publish_all()
            except Exception:
                logger.exception("MQTT state publish failed")
