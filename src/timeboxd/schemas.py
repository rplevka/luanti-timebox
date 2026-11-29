from __future__ import annotations

from pydantic import BaseModel, Field


class StartSessionRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)
    client_id: str = Field(min_length=1, max_length=128)
    world_name: str | None = Field(default=None, max_length=128)


class HeartbeatRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)


class EndSessionRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)
    reported_elapsed_seconds: int | None = Field(default=None, ge=0)
