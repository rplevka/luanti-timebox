from __future__ import annotations

from pydantic import BaseModel, Field


class StartSessionRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)
    client_id: str = Field(min_length=1, max_length=128)
    world_name: str | None = Field(default=None, max_length=128)
    device_id: str | None = Field(default=None, min_length=1, max_length=128)


class HeartbeatRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)
    device_id: str | None = Field(default=None, min_length=1, max_length=128)


class EndSessionRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)
    reported_elapsed_seconds: int | None = Field(default=None, ge=0)
    device_id: str | None = Field(default=None, min_length=1, max_length=128)


class CreateKidRequest(BaseModel):
    id: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=64)
    luanti_name: str | None = Field(default=None, min_length=1, max_length=64)


class UpdateKidRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=64)
    active: bool | None = None


class AddNameRequest(BaseModel):
    luanti_name: str = Field(min_length=1, max_length=64)


class AddDeviceRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)


class CreditRequest(BaseModel):
    seconds: int = Field(gt=0)
    reason: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=100)


class AdjustmentRequest(BaseModel):
    seconds: int
    reason: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=100)
