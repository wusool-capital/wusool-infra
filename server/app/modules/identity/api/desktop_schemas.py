"""Scribe desktop sign-in DTOs: snake_case like the other `/desktop/*` endpoints."""

from datetime import datetime

from pydantic import BaseModel, Field


class DesktopTokenRequest(BaseModel):
    code: str = Field(min_length=1, max_length=4096)
    code_verifier: str = Field(min_length=43, max_length=128, pattern=r"^[A-Za-z0-9._~-]+$")


class DesktopUserView(BaseModel):
    name: str
    email: str


class DesktopSessionView(BaseModel):
    session: str
    expires_at: datetime
    user: DesktopUserView
