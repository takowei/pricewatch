"""User response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    telegram_chat_id: str | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class UserUpdateRequest(BaseModel):
    telegram_chat_id: str | None = Field(default=None, max_length=64)

    @field_validator("telegram_chat_id")
    @classmethod
    def blank_means_unbind(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip() or None
