"""Request and response shapes for the consent endpoints."""

from pydantic import BaseModel, Field


class ProcessorOut(BaseModel):
    name: str
    purpose: str
    country: str


class ConsentTextOut(BaseModel):
    version: str
    lang: str
    title: str
    body_md: str
    processors: list[ProcessorOut]


class AcceptIn(BaseModel):
    version: str = Field(min_length=1, max_length=32)
    birth_year: int = Field(ge=1920, le=2026)
    guardian_phone: str | None = Field(default=None, min_length=5, max_length=32)


class GuardianVerifyIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class ConsentStatusOut(BaseModel):
    status: str
    version: str | None = None
