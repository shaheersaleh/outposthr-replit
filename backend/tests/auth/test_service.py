from __future__ import annotations

import unittest
from dataclasses import replace
from uuid import UUID, uuid4

from app.auth.contracts import AuthUser, OAuthIdentity
from app.auth.errors import EmailAlreadyRegistered, InactiveUser, InvalidCredentials
from app.auth.security import PasswordHasher, TokenCodec
from app.auth.service import AuthService


class FakeUserRepository:
    def __init__(self) -> None:
        self.users: dict[UUID, AuthUser] = {}
        self.accounts: dict[tuple[str, str], UUID] = {}

    async def get_by_id(self, user_id: UUID) -> AuthUser | None:
        return self.users.get(user_id)

    async def get_by_email(self, normalized_email: str) -> AuthUser | None:
        return next(
            (user for user in self.users.values() if user.email == normalized_email),
            None,
        )

    async def get_by_oauth_account(
        self, provider: str, provider_account_id: str
    ) -> AuthUser | None:
        user_id = self.accounts.get((provider, provider_account_id))
        return self.users.get(user_id) if user_id else None

    async def create_password_user(
        self, *, email: str, full_name: str, password_hash: str
    ) -> AuthUser:
        user = AuthUser(
            id=uuid4(),
            email=email,
            full_name=full_name,
            password_hash=password_hash,
            onboarding_complete=False,
        )
        self.users[user.id] = user
        return user

    async def create_oauth_user(self, identity: OAuthIdentity) -> AuthUser:
        user = AuthUser(
            id=uuid4(),
            email=identity.email.casefold(),
            full_name=identity.full_name,
            password_hash=None,
            onboarding_complete=False,
        )
        self.users[user.id] = user
        self.accounts[(identity.provider, identity.provider_account_id)] = user.id
        return user

    async def link_oauth_account(
        self, *, user_id: UUID, identity: OAuthIdentity
    ) -> AuthUser:
        self.accounts[(identity.provider, identity.provider_account_id)] = user_id
        return self.users[user_id]


class AuthServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.users = FakeUserRepository()
        self.service = AuthService(
            users=self.users,
            password_hasher=PasswordHasher(),
            tokens=TokenCodec(secret="t" * 32, issuer="outpost-tests"),
            session_ttl_seconds=3600,
        )

    async def test_signup_normalizes_email_and_rejects_duplicates(self) -> None:
        user = await self.service.signup(
            email="  Alex@Example.COM ",
            full_name=" Alex Rivera ",
            password="password123",
        )

        self.assertEqual(user.email, "alex@example.com")
        self.assertEqual(user.full_name, "Alex Rivera")
        self.assertFalse(user.onboarding_complete)
        with self.assertRaises(EmailAlreadyRegistered):
            await self.service.signup(
                email="ALEX@example.com", full_name="Other", password="password123"
            )

    async def test_login_uses_generic_invalid_credentials_failure(self) -> None:
        await self.service.signup(
            email="alex@example.com", full_name="Alex", password="password123"
        )

        logged_in = await self.service.login(
            email="Alex@Example.com", password="password123"
        )
        self.assertEqual(logged_in.email, "alex@example.com")
        with self.assertRaises(InvalidCredentials):
            await self.service.login(
                email="alex@example.com", password="incorrect-password"
            )
        with self.assertRaises(InvalidCredentials):
            await self.service.login(
                email="missing@example.com", password="incorrect-password"
            )

    async def test_session_preserves_onboarding_status_and_rejects_inactive_user(
        self,
    ) -> None:
        user = await self.service.signup(
            email="alex@example.com", full_name="Alex", password="password123"
        )
        completed = replace(user, onboarding_complete=True)
        self.users.users[user.id] = completed

        resolved = await self.service.user_from_session(
            self.service.create_session(completed)
        )
        self.assertTrue(resolved.onboarding_complete)

        self.users.users[user.id] = replace(completed, is_active=False)
        with self.assertRaises(InactiveUser):
            await self.service.user_from_session(self.service.create_session(completed))

    async def test_oauth_links_verified_identity_to_existing_email(self) -> None:
        existing = await self.service.signup(
            email="alex@example.com", full_name="Alex", password="password123"
        )
        identity = OAuthIdentity(
            provider="github",
            provider_account_id="42",
            email="Alex@Example.com",
            full_name="Alex Rivera",
        )

        resolved = await self.service.resolve_oauth_identity(identity)

        self.assertEqual(resolved.id, existing.id)
        self.assertEqual(self.users.accounts[("github", "42")], existing.id)


if __name__ == "__main__":
    unittest.main()
