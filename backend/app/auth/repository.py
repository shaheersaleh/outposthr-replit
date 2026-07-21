"""PostgreSQL adapter for the auth repository contract."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from psycopg import errors as psycopg_errors
from psycopg_pool import AsyncConnectionPool

from .contracts import AuthUser, OAuthIdentity
from .errors import EmailAlreadyRegistered, OAuthFailure
from .service import normalize_email


USER_PROJECTION = """
  id,
  email,
  COALESCE(full_name, split_part(email, '@', 1)) AS full_name,
  password_hash,
  (onboarding_completed_at IS NOT NULL) AS onboarding_complete,
  (status = 'active') AS is_active,
  (profile_photo IS NOT NULL) AS has_profile_photo,
  profile_photo_updated_at
"""

OAUTH_USER_PROJECTION = """
  u.id,
  u.email,
  COALESCE(u.full_name, split_part(u.email, '@', 1)) AS full_name,
  u.password_hash,
  (u.onboarding_completed_at IS NOT NULL) AS onboarding_complete,
  (u.status = 'active') AS is_active,
  (u.profile_photo IS NOT NULL) AS has_profile_photo,
  u.profile_photo_updated_at
"""


class PsycopgUserRepository:
    """Auth persistence backed by the foundation-owned psycopg pool."""

    def __init__(self, pool: Callable[[], AsyncConnectionPool]) -> None:
        self._pool = pool

    @staticmethod
    def _to_user(row: dict[str, Any] | None) -> AuthUser | None:
        if row is None:
            return None
        return AuthUser(
            id=row["id"],
            email=row["email"],
            full_name=row["full_name"],
            password_hash=row["password_hash"],
            onboarding_complete=row["onboarding_complete"],
            is_active=row["is_active"],
            has_profile_photo=row["has_profile_photo"],
            profile_photo_updated_at=row["profile_photo_updated_at"],
        )

    async def get_by_id(self, user_id: UUID) -> AuthUser | None:
        async with self._pool().connection() as connection:
            cursor = await connection.execute(
                f"SELECT {USER_PROJECTION} FROM users "
                "WHERE id = %s AND deleted_at IS NULL",
                (user_id,),
            )
            return self._to_user(await cursor.fetchone())

    async def get_by_email(self, normalized_email: str) -> AuthUser | None:
        async with self._pool().connection() as connection:
            cursor = await connection.execute(
                f"SELECT {USER_PROJECTION} FROM users "
                "WHERE lower(email) = %s AND deleted_at IS NULL",
                (normalize_email(normalized_email),),
            )
            return self._to_user(await cursor.fetchone())

    async def get_by_oauth_account(
        self, provider: str, provider_account_id: str
    ) -> AuthUser | None:
        async with self._pool().connection() as connection:
            cursor = await connection.execute(
                f"SELECT {OAUTH_USER_PROJECTION} "
                "FROM oauth_accounts AS account "
                "JOIN users AS u ON u.id = account.user_id "
                "WHERE account.provider = %s AND account.provider_account_id = %s "
                "AND u.deleted_at IS NULL",
                (provider, provider_account_id),
            )
            return self._to_user(await cursor.fetchone())

    async def create_password_user(
        self, *, email: str, full_name: str, password_hash: str
    ) -> AuthUser:
        try:
            async with self._pool().connection() as connection:
                cursor = await connection.execute(
                    "INSERT INTO users (email, full_name, password_hash) "
                    f"VALUES (%s, %s, %s) RETURNING {USER_PROJECTION}",
                    (normalize_email(email), full_name, password_hash),
                )
                user = self._to_user(await cursor.fetchone())
        except psycopg_errors.UniqueViolation as exc:
            raise EmailAlreadyRegistered from exc
        if user is None:  # pragma: no cover - INSERT RETURNING invariant
            raise RuntimeError("Password user insert returned no row")
        return user

    async def create_oauth_user(self, identity: OAuthIdentity) -> AuthUser:
        try:
            async with self._pool().connection() as connection:
                async with connection.transaction():
                    cursor = await connection.execute(
                        "INSERT INTO users "
                        "(email, full_name, auth_provider, auth_provider_subject) "
                        f"VALUES (%s, %s, %s, %s) RETURNING {USER_PROJECTION}",
                        (
                            normalize_email(identity.email),
                            identity.full_name,
                            identity.provider,
                            identity.provider_account_id,
                        ),
                    )
                    user = self._to_user(await cursor.fetchone())
                    if user is None:  # pragma: no cover - INSERT RETURNING invariant
                        raise RuntimeError("OAuth user insert returned no row")
                    await connection.execute(
                        "INSERT INTO oauth_accounts "
                        "(user_id, provider, provider_account_id) VALUES (%s, %s, %s)",
                        (user.id, identity.provider, identity.provider_account_id),
                    )
                    return user
        except psycopg_errors.UniqueViolation:
            existing = await self.get_by_oauth_account(
                identity.provider, identity.provider_account_id
            )
            if existing is not None:
                return existing
            existing = await self.get_by_email(normalize_email(identity.email))
            if existing is not None:
                return await self.link_oauth_account(
                    user_id=existing.id, identity=identity
                )
            raise

    async def link_oauth_account(
        self, *, user_id: UUID, identity: OAuthIdentity
    ) -> AuthUser:
        async with self._pool().connection() as connection:
            cursor = await connection.execute(
                "INSERT INTO oauth_accounts (user_id, provider, provider_account_id) "
                "VALUES (%s, %s, %s) "
                "ON CONFLICT DO NOTHING "
                "RETURNING user_id",
                (user_id, identity.provider, identity.provider_account_id),
            )
            linked = await cursor.fetchone()
            if linked is None:
                cursor = await connection.execute(
                    "SELECT user_id FROM oauth_accounts "
                    "WHERE provider = %s AND provider_account_id = %s",
                    (identity.provider, identity.provider_account_id),
                )
                linked = await cursor.fetchone()
            if linked is None or linked["user_id"] != user_id:
                raise OAuthFailure("OAuth account is linked to another user")

        user = await self.get_by_id(user_id)
        if user is None:
            raise OAuthFailure("OAuth account user no longer exists")
        return user
