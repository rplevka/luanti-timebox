from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from timeboxd.mqtt import (
    MqttManager,
    MqttSettings,
    apply_command,
    discovery_messages,
    normalize_base_topic,
    normalize_discovery_prefix,
    parse_command_topic,
    state_payload,
    topics_for,
)
from timeboxd.settings_cipher import SettingsCipher


class FakeClient:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.published: list[tuple] = []
        self.subscribed: list[tuple] = []
        self.connect_args = None
        self.loop_started = False
        self.loop_stopped = False
        self.disconnected = False
        self.username = None
        self.password = None
        self.will = None
        self.reconnect = None
        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None

    def username_pw_set(self, username, password=None):
        self.username = username
        self.password = password

    def tls_set(self):
        pass

    def will_set(self, topic, payload, qos=0, retain=False):
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, minimum, maximum):
        self.reconnect = (minimum, maximum)

    def connect_async(self, host, port, keepalive=60):
        self.connect_args = (host, port, keepalive)

    def loop_start(self):
        self.loop_started = True

    def loop_stop(self):
        self.loop_stopped = True

    def disconnect(self):
        self.disconnected = True

    def subscribe(self, topic, qos=0):
        self.subscribed.append((topic, qos))

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.published.append((topic, payload, qos, retain))


def test_settings_cipher_round_trip_and_wrong_key():
    cipher = SettingsCipher("admin")
    token = cipher.encrypt("broker-secret")
    assert "broker-secret" not in token
    assert cipher.decrypt(token) == "broker-secret"
    with pytest.raises(ValueError):
        SettingsCipher("other").decrypt(token)


def test_topic_normalization_and_state():
    assert normalize_base_topic(" /luanti timebox/ ") == "luanti_timebox"
    assert normalize_discovery_prefix("") == "homeassistant"
    settings = MqttSettings(base_topic="luanti-timebox", discovery_prefix="homeassistant")
    topics = topics_for(settings, "kid1")
    assert topics["state"] == "luanti-timebox/kids/kid1/state"
    assert topics["balance_set"] == "luanti-timebox/kids/kid1/balance/set"
    assert topics["add"] == "luanti-timebox/kids/kid1/add"
    assert topics["subtract"] == "luanti-timebox/kids/kid1/subtract"
    assert topics["availability"] == "luanti-timebox/status"
    state = state_payload(
        {"id": "kid1", "display_name": "Kid One", "balance_seconds": 630, "active": 1},
        True,
        1234,
    )
    assert state["balance_minutes"] == 10.5
    assert state["playing"] is True
    assert state["updated_at"] == 1234


def test_discovery_messages_expose_controls():
    settings = MqttSettings(base_topic="luanti-timebox")
    kid = {
        "id": "kid1",
        "display_name": "Kid One",
        "balance_seconds": 600,
        "active": 1,
    }
    messages = discovery_messages(settings, kid)
    assert len(messages) == 7
    balance_topic = "homeassistant/sensor/luanti_timebox_kid1_balance/config"
    number_topic = "homeassistant/number/luanti_timebox_kid1_balance_set/config"
    playing_topic = "homeassistant/binary_sensor/luanti_timebox_kid1_playing/config"
    assert balance_topic in messages
    number = json.loads(messages[number_topic])
    assert number["command_topic"] == "luanti-timebox/kids/kid1/balance/set"
    assert number["min"] == 0
    assert number["max"] == 1440
    assert number["device"]["identifiers"] == ["luanti_timebox_kid1"]
    assert number["availability_topic"] == "luanti-timebox/status"
    assert "Add 5 minutes" in messages[
        "homeassistant/button/luanti_timebox_kid1_add_5/config"
    ]
    add = json.loads(messages["homeassistant/button/luanti_timebox_kid1_add_5/config"])
    assert add["command_topic"] == "luanti-timebox/kids/kid1/add"
    assert add["payload_press"] == "5"
    playing = json.loads(messages[playing_topic])
    assert "value_json.playing" in playing["value_template"]


def test_parse_command_topic_and_apply_command(db, kid):
    settings = MqttSettings(base_topic="luanti-timebox")
    assert parse_command_topic(settings, "luanti-timebox/kids/kid1/add") == (
        "kid1",
        "add",
    )
    assert parse_command_topic(settings, "other/kids/kid1/add") is None
    assert parse_command_topic(settings, "luanti-timebox/kids/kid1/nope") is None

    with db.transaction() as conn:
        assert apply_command(
            conn, settings, "luanti-timebox/kids/kid1/add", "5", 2000
        ) == "kid1"
        assert conn.execute(
            "SELECT balance_seconds FROM kids WHERE id='kid1'"
        ).fetchone()[0] == 900
        assert apply_command(
            conn, settings, "luanti-timebox/kids/kid1/balance/set", "2", 2001
        ) == "kid1"
        assert conn.execute(
            "SELECT balance_seconds FROM kids WHERE id='kid1'"
        ).fetchone()[0] == 120
        assert apply_command(
            conn, settings, "luanti-timebox/kids/kid1/subtract", "5", 2002
        ) == "kid1"
        assert conn.execute(
            "SELECT balance_seconds FROM kids WHERE id='kid1'"
        ).fetchone()[0] == 0
        assert apply_command(
            conn, settings, "luanti-timebox/kids/kid1/add", "bad", 2003
        ) is None
        assert apply_command(
            conn, settings, "luanti-timebox/kids/nope/add", "5", 2004
        ) is None


def test_manager_connect_publish_and_command(db, clock, kid):
    fake = FakeClient("cid")
    cipher = SettingsCipher("admin")
    manager = MqttManager(
        db, clock, cipher, poll_interval=60, client_factory=lambda _: fake
    )
    settings = MqttSettings(
        enabled=True,
        host="broker.local",
        port=1883,
        username="ha",
        discovery_enabled=True,
    )
    manager.configure(settings, "broker-secret")
    assert fake.username == "ha"
    assert fake.password == "broker-secret"
    assert fake.will == ("luanti-timebox/status", "offline", 1, True)
    assert fake.connect_args == ("broker.local", 1883, 30)
    assert fake.loop_started

    fake.on_connect(fake, None, None, 0, None)
    assert manager.status()["connected"] is True
    assert ("luanti-timebox/status", "online", 1, True) in fake.published
    assert {
        "luanti-timebox/kids/+/balance/set",
        "luanti-timebox/kids/+/add",
        "luanti-timebox/kids/+/subtract",
    } <= {topic for topic, _ in fake.subscribed}
    state_messages = [
        payload
        for topic, payload, _, _ in fake.published
        if topic == "luanti-timebox/kids/kid1/state"
    ]
    assert state_messages
    state = json.loads(state_messages[-1])
    assert state["balance_minutes"] == 10.0
    assert state["playing"] is False

    fake.on_message(
        fake,
        None,
        SimpleNamespace(
            topic="luanti-timebox/kids/kid1/add", payload=b"5"
        ),
    )
    state_messages = [
        payload
        for topic, payload, _, _ in fake.published
        if topic == "luanti-timebox/kids/kid1/state"
    ]
    assert json.loads(state_messages[-1])["balance_minutes"] == 15.0
    with db.read() as conn:
        assert conn.execute(
            "SELECT balance_seconds FROM kids WHERE id='kid1'"
        ).fetchone()[0] == 900
    manager.stop()
    assert fake.disconnected
    assert fake.loop_stopped
