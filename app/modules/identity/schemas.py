"""Request and response shapes for the identity endpoints."""

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class SocialIn(BaseModel):
    provider: Literal["apple", "google"]
    id_token: str = Field(min_length=20, max_length=8192)
    nonce: str | None = Field(default=None, max_length=256)
    # Apple only: the one-time code of this sign-in (docs/api-v1.md). An app that sends none still signs in.
    authorization_code: str | None = Field(default=None, max_length=1024)
    invite_code: str | None = Field(default=None, max_length=32)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    is_new: bool


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 (OAuth token type, not a secret)
    expires_in_s: int
    user: UserOut
