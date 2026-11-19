"""Request and response shapes for the identity endpoints."""

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class OtpRequestIn(BaseModel):
    phone: str = Field(min_length=5, max_length=32)


class OtpVerifyIn(BaseModel):
    phone: str = Field(min_length=5, max_length=32)
    code: str = Field(pattern=r"^\d{6}$")
    invite_code: str | None = Field(default=None, max_length=32)  # beta mode, new accounts (docs/beta-v1.md)


class SocialIn(BaseModel):
    provider: Literal["apple", "google"]
    id_token: str = Field(min_length=20, max_length=8192)
    nonce: str | None = Field(default=None, max_length=256)
    invite_code: str | None = Field(default=None, max_length=32)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    phone: str | None
    is_new: bool


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 (OAuth token type, not a secret)
    expires_in_s: int
    user: UserOut
