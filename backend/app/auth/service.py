"""Authentication use cases independent of FastAPI and PostgreSQL."""

from __future__ import annotations

from uuid import UUID

from .contracts import AuthUser, OAuthIdentity, UserRepository
from .errors import (
    EmailAlreadyRegistered,
    InactiveUser,
    InvalidCredentials,
    InvalidSession,
)
from .security import PasswordHasher, TokenCodec


def normalize_email(email: str) -> str:
    return email.strip().casefold()


class AuthService:
    def __init__(
        self,
        *,
        users: UserRepository,
        password_hasher: PasswordHasher,
        tokens: TokenCodec,
        session_ttl_seconds: int,
    ) -> None:
        self._users = users
        self._passwords = password_hasher
        self._tokens = tokens
        self._session_ttl_seconds = session_ttl_seconds
        self._dummy_password_hash = password_hasher.hash("auth-timing-placeholder")

    async def signup(self, *, email: str, full_name: str, password: str) -> AuthUser:
        normalized_email = normalize_email(email)
        if await self._users.get_by_email(normalized_email):
            raise EmailAlreadyRegistered
        return await self._users.create_password_user(
            email=normalized_email,
            full_name=full_name.strip(),
            password_hash=self._passwords.hash(password),
        )

    async def login(self, *, email: str, password: str) -> AuthUser:
        user = await self._users.get_by_email(normalize_email(email))
        password_hash = (
            user.password_hash
            if user is not None and user.password_hash is not None
            else self._dummy_password_hash
        )
        password_is_valid = self._passwords.verify(password, password_hash)
        if user is None or user.password_hash is None or not password_is_valid:
            raise InvalidCredentials
        self._ensure_active(user)
        return user

    async def resolve_oauth_identity(self, identity: OAuthIdentity) -> AuthUser:
        user = await self._users.get_by_oauth_account(
            identity.provider, identity.provider_account_id
        )
        if user is None:
            user = await self._users.get_by_email(normalize_email(identity.email))
            if user is None:
                user = await self._users.create_oauth_user(
                    OAuthIdentity(
                        provider=identity.provider,
                        provider_account_id=identity.provider_account_id,
                        email=normalize_email(identity.email),
                        full_name=identity.full_name.strip(),
                    )
                )
            else:
                user = await self._users.link_oauth_account(
                    user_id=user.id, identity=identity
                )
        self._ensure_active(user)
        return user

    async def user_from_session(self, session_token: str) -> AuthUser:
        claims = self._tokens.decode(session_token, expected_type="session")
        try:
            user_id = UUID(claims.subject)
        except ValueError:
            raise InvalidSession from None
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise InvalidSession
        self._ensure_active(user)
        return user

    def create_session(self, user: AuthUser) -> str:
        return self._tokens.encode(
            subject=str(user.id),
            token_type="session",
            ttl_seconds=self._session_ttl_seconds,
        )

    @staticmethod
    def _ensure_active(user: AuthUser) -> None:
        if not user.is_active:
            raise InactiveUser
