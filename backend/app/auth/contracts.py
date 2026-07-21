"""Contracts between auth and the foundation-owned persistence layer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuthUser:
    """The subset of the shared user record required by auth."""

    id: UUID
    email: str
    full_name: str
    password_hash: str | None
    onboarding_complete: bool
    is_active: bool = True
    has_profile_photo: bool = False
    profile_photo_updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class OAuthIdentity:
    provider: str
    provider_account_id: str
    email: str
    full_name: str


class UserRepository(Protocol):
    """Implemented by foundations using its PostgreSQL session and models.

    Implementations must make email lookup case-insensitive and enforce unique
    constraints on normalized user email and ``(provider, provider_account_id)``.
    """

    async def get_by_id(self, user_id: UUID) -> AuthUser | None: ...

    async def get_by_email(self, normalized_email: str) -> AuthUser | None: ...

    async def get_by_oauth_account(
        self, provider: str, provider_account_id: str
    ) -> AuthUser | None: ...

    async def create_password_user(
        self, *, email: str, full_name: str, password_hash: str
    ) -> AuthUser: ...

    async def create_oauth_user(self, identity: OAuthIdentity) -> AuthUser: ...

    async def link_oauth_account(
        self, *, user_id: UUID, identity: OAuthIdentity
    ) -> AuthUser: ...
