from __future__ import annotations

import unittest

from app.auth.errors import InvalidSession
from app.auth.security import PasswordHasher, TokenCodec


class PasswordHasherTests(unittest.TestCase):
    def test_hashes_are_salted_and_verifiable(self) -> None:
        hasher = PasswordHasher()

        first = hasher.hash("correct horse battery staple")
        second = hasher.hash("correct horse battery staple")

        self.assertNotEqual(first, second)
        self.assertTrue(hasher.verify("correct horse battery staple", first))
        self.assertFalse(hasher.verify("wrong password", first))
        self.assertFalse(hasher.verify("anything", "not-a-valid-hash"))


class TokenCodecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.codec = TokenCodec(secret="s" * 32, issuer="outpost-tests")

    def test_round_trip_enforces_type_and_preserves_extra_claims(self) -> None:
        token = self.codec.encode(
            subject="user-123",
            token_type="session",
            ttl_seconds=60,
            extra={"scope": "user"},
        )

        claims = self.codec.decode(token, expected_type="session")

        self.assertEqual(claims.subject, "user-123")
        self.assertEqual(claims.extra, {"scope": "user"})
        with self.assertRaises(InvalidSession):
            self.codec.decode(token, expected_type="oauth_state")

    def test_rejects_tampered_and_expired_tokens(self) -> None:
        token = self.codec.encode(
            subject="user-123", token_type="session", ttl_seconds=60
        )
        header, payload, signature = token.split(".")
        replacement = "A" if signature[0] != "A" else "B"
        tampered = f"{header}.{payload}.{replacement}{signature[1:]}"
        expired = self.codec.encode(
            subject="user-123", token_type="session", ttl_seconds=-1
        )

        with self.assertRaises(InvalidSession):
            self.codec.decode(tampered, expected_type="session")
        with self.assertRaises(InvalidSession):
            self.codec.decode(expired, expected_type="session")


if __name__ == "__main__":
    unittest.main()
