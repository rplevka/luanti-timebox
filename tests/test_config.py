import pytest

from timeboxd.config import Settings


def test_settings_defaults_and_required_tokens():
    s = Settings.from_env({"ADMIN_TOKEN": "admin", "MOD_TOKEN": "mod"})
    assert s.db_path == "/data/timebox.db"
    assert s.heartbeat_seconds == 30
    assert s.stale_after_seconds == 90
    assert s.reaper_grace_seconds == 30
    assert s.settlement_window_seconds == 86400
    assert s.credit_token is None
    with pytest.raises(ValueError):
        Settings.from_env({"ADMIN_TOKEN": "admin"})


def test_settings_parses_optional_values():
    s = Settings.from_env(
        {
            "ADMIN_TOKEN": "a",
            "MOD_TOKEN": "m",
            "CREDIT_TOKEN": "c",
            "TIMEBOX_DB_PATH": "/tmp/t.db",
            "HEARTBEAT_SECONDS": "15",
        }
    )
    assert s.credit_token == "c"
    assert s.db_path == "/tmp/t.db"
    assert s.heartbeat_seconds == 15
