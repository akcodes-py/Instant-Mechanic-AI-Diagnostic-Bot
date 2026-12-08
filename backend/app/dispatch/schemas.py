"""Pydantic payloads for the Phase 3 dispatch endpoints."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.constants import SERVICE_TYPES


class JobCreateRequest(BaseModel):
    session_id: str | None = None
    skill: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, value: str) -> str:
        if value not in SERVICE_TYPES:
            raise ValueError("Unknown service type.")
        return value

    @field_validator("session_id")
    @classmethod
    def validate_session(cls, value: str | None) -> str | None:
        if value is not None and len(value) > 64:
            raise ValueError("Invalid session id.")
        return value


class MechanicActionRequest(BaseModel):
    mechanic_id: str
    token: str | None = None

    @field_validator("mechanic_id")
    @classmethod
    def validate_mechanic(cls, value: str) -> str:
        if not value or len(value) > 64:
            raise ValueError("Invalid mechanic id.")
        return value


class PresenceRequest(BaseModel):
    mechanic_id: str
    skill: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    online: bool = True
    rating: float = Field(default=0.0, ge=0, le=5)
    phone: str | None = None

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, value: str) -> str:
        if value not in SERVICE_TYPES:
            raise ValueError("Unknown service type.")
        return value

    @field_validator("mechanic_id")
    @classmethod
    def validate_mechanic(cls, value: str) -> str:
        if not value or len(value) > 64:
            raise ValueError("Invalid mechanic id.")
        return value
