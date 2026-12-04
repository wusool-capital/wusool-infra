"""Identity view models: camelCase on the wire, frozen."""

from typing import Self
from zoneinfo import ZoneInfo

import phonenumbers
from phonenumbers import PhoneNumberFormat
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.modules.identity.domain.profile import ProfileChanges


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True, frozen=True
    )


class MeView(ApiModel):
    """The signed-in person. Without a core row, profile fields are null and lists empty."""

    id: str
    name: str
    email: str
    full_name: str | None = None
    title: str | None = None
    whatsapp: str | None = None
    time_zone: str | None = None
    slack_user_id: str | None = None
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)


class ProfilePatch(ApiModel):
    """Only the fields sent change. `fullName` and `timeZone` cannot be cleared."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True, extra="forbid"
    )

    full_name: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    whatsapp: str | None = Field(default=None, max_length=32)
    time_zone: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _something_was_sent(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one field")
        return self

    @field_validator("full_name", "time_zone")
    @classmethod
    def _cannot_be_cleared(cls, value: str | None) -> str:
        if value is None or not value.strip():
            raise ValueError("cannot be cleared")
        return value.strip()

    @field_validator("title")
    @classmethod
    def _blank_title_clears(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @field_validator("time_zone")
    @classmethod
    def _is_time_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError) as exc:
            raise ValueError(f'"{value}" is not an IANA time zone, such as Asia/Dubai') from exc
        return value

    @field_validator("whatsapp")
    @classmethod
    def _is_e164(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            number = phonenumbers.parse(value.strip(), None)
        except phonenumbers.NumberParseException as exc:
            raise ValueError(
                "whatsapp needs an international number, such as +971501234567"
            ) from exc
        if not phonenumbers.is_valid_number(number):
            raise ValueError("whatsapp is not a valid phone number")
        return phonenumbers.format_number(number, PhoneNumberFormat.E164)

    def to_domain(self) -> ProfileChanges:
        return ProfileChanges(
            sent=frozenset(self.model_fields_set),
            full_name=self.full_name,
            title=self.title,
            whatsapp=self.whatsapp,
            time_zone=self.time_zone,
        )


class LogoutView(ApiModel):
    logout_url: str
