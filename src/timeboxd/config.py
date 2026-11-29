from __future__ import annotations

from dataclasses import dataclass
from os import environ
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    db_path: str
    admin_token: str
    mod_token: str
    credit_token: str | None = None
    heartbeat_seconds: int = 30
    stale_after_seconds: int = 90
    reaper_grace_seconds: int = 30
    settlement_window_seconds: int = 86400
    reaper_interval_seconds: int = 30

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = environ if env is None else env

        admin_token = env.get("ADMIN_TOKEN", "")
        if not admin_token:
            raise ValueError("ADMIN_TOKEN is required")
        mod_token = env.get("MOD_TOKEN", "")
        if not mod_token:
            raise ValueError("MOD_TOKEN is required")

        def integer(name: str, default: int) -> int:
            raw = env.get(name)
            if raw is None or raw == "":
                return default
            try:
                value = int(raw)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer") from exc
            if value <= 0:
                raise ValueError(f"{name} must be positive")
            return value

        return cls(
            db_path=env.get("TIMEBOX_DB_PATH", "/data/timebox.db"),
            admin_token=admin_token,
            mod_token=mod_token,
            credit_token=env.get("CREDIT_TOKEN") or None,
            heartbeat_seconds=integer("HEARTBEAT_SECONDS", 30),
            stale_after_seconds=integer("STALE_AFTER_SECONDS", 90),
            reaper_grace_seconds=integer("REAPER_GRACE_SECONDS", 30),
            settlement_window_seconds=integer("SETTLEMENT_WINDOW_SECONDS", 86400),
            reaper_interval_seconds=integer("REAPER_INTERVAL_SECONDS", 30),
        )
