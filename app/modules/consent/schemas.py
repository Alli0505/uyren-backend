"""Request and response shapes for the consent endpoints."""

from pydantic import BaseModel, Field, StrictBool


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
    # A parent or guardian ticked the box on the learner's device. Required when the learner may be under 18.
    guardian_confirmed: StrictBool = False


class ConsentStatusOut(BaseModel):
    status: str
    version: str | None = None
