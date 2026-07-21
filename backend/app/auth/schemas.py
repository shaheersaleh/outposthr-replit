"""HTTP request and response schemas for auth endpoints."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .contracts import AuthUser

_EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class SignupRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=1024)
    full_name: str = Field(min_length=1, max_length=120)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        if not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class PublicUser(BaseModel):
    id: UUID
    email: str
    full_name: str
    onboarding_complete: bool
    has_profile_photo: bool = False
    profile_photo_updated_at: datetime | None = None

    @classmethod
    def from_auth_user(cls, user: AuthUser) -> "PublicUser":
        return cls(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            onboarding_complete=user.onboarding_complete,
            has_profile_photo=user.has_profile_photo,
            profile_photo_updated_at=user.profile_photo_updated_at,
        )


class AuthResponse(BaseModel):
    user: PublicUser
    onboarding_complete: bool

    @classmethod
    def from_auth_user(cls, user: AuthUser) -> "AuthResponse":
        return cls(
            user=PublicUser.from_auth_user(user),
            onboarding_complete=user.onboarding_complete,
        )


class MessageResponse(BaseModel):
    message: str


class ErrorDetail(BaseModel):
    message: str
    code: str


class ErrorResponse(BaseModel):
    detail: ErrorDetail
