"""Watchlist request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

MAX_PRICE_LIMIT = 2_147_483_647  # PostgreSQL INTEGER upper bound

Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
MaxPrice = Annotated[int, Field(ge=0, le=MAX_PRICE_LIMIT)]


class WatchlistCreateRequest(BaseModel):
    keyword: Keyword
    max_price: MaxPrice | None = None


class WatchlistUpdateRequest(BaseModel):
    keyword: Keyword | None = None
    max_price: MaxPrice | None = None
    is_active: bool | None = None


class WatchlistResponse(BaseModel):
    id: int
    user_id: int
    keyword: str
    max_price: int | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
