"""Password hashing and signed-token primitives with no database coupling."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from .errors import InvalidSession


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


class PasswordHasher:
    """Versioned scrypt password hashes using Python's standard library."""

    algorithm = "scrypt"
    n = 2**14
    r = 8
    p = 1
    dklen = 64

    def hash(self, password: str) -> str:
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=self.n,
            r=self.r,
            p=self.p,
            dklen=self.dklen,
        )
        return "$".join(
            (
                self.algorithm,
                str(self.n),
                str(self.r),
                str(self.p),
                _b64encode(salt),
                _b64encode(digest),
            )
        )

    def verify(self, password: str, encoded_hash: str) -> bool:
        try:
            algorithm, n, r, p, salt, expected = encoded_hash.split("$", 5)
            if algorithm != self.algorithm:
                return False
            parsed_n, parsed_r, parsed_p = int(n), int(r), int(p)
            expected_digest = _b64decode(expected)
            if (parsed_n, parsed_r, parsed_p) != (self.n, self.r, self.p) or len(
                expected_digest
            ) != self.dklen:
                return False
            actual = hashlib.scrypt(
                password.encode("utf-8"),
                salt=_b64decode(salt),
                n=parsed_n,
                r=parsed_r,
                p=parsed_p,
                dklen=self.dklen,
            )
            return hmac.compare_digest(actual, expected_digest)
        except (TypeError, ValueError, binascii.Error):
            return False


@dataclass(frozen=True, slots=True)
class TokenClaims:
    subject: str
    token_type: str
    expires_at: int
    extra: dict[str, Any]


class TokenCodec:
    """Small HS256 JWT codec for session and OAuth-state tokens."""

    def __init__(self, *, secret: str, issuer: str) -> None:
        if len(secret.encode("utf-8")) < 32:
            raise ValueError("Auth token secret must be at least 32 bytes")
        self._secret = secret.encode("utf-8")
        self._issuer = issuer

    def encode(
        self,
        *,
        subject: str,
        token_type: str,
        ttl_seconds: int,
        extra: dict[str, Any] | None = None,
    ) -> str:
        now = int(time.time())
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "sub": subject,
            "type": token_type,
            "iss": self._issuer,
            "iat": now,
            "exp": now + ttl_seconds,
            "jti": secrets.token_urlsafe(16),
            **(extra or {}),
        }
        segments = (
            _b64encode(json.dumps(header, separators=(",", ":")).encode()),
            _b64encode(json.dumps(payload, separators=(",", ":")).encode()),
        )
        unsigned = ".".join(segments)
        signature = hmac.new(self._secret, unsigned.encode(), hashlib.sha256).digest()
        return f"{unsigned}.{_b64encode(signature)}"

    def decode(self, token: str, *, expected_type: str) -> TokenClaims:
        try:
            encoded_header, encoded_payload, encoded_signature = token.split(".")
            unsigned = f"{encoded_header}.{encoded_payload}"
            expected_signature = hmac.new(
                self._secret, unsigned.encode(), hashlib.sha256
            ).digest()
            if not hmac.compare_digest(
                expected_signature, _b64decode(encoded_signature)
            ):
                raise InvalidSession

            header = json.loads(_b64decode(encoded_header))
            payload = json.loads(_b64decode(encoded_payload))
            if header != {"alg": "HS256", "typ": "JWT"}:
                raise InvalidSession
            if payload.get("iss") != self._issuer:
                raise InvalidSession
            if payload.get("type") != expected_type:
                raise InvalidSession
            if not isinstance(payload.get("exp"), int) or payload["exp"] <= int(
                time.time()
            ):
                raise InvalidSession
            if not isinstance(payload.get("sub"), str):
                raise InvalidSession
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            binascii.Error,
            json.JSONDecodeError,
        ):
            raise InvalidSession from None

        reserved = {"sub", "type", "iss", "iat", "exp", "jti"}
        return TokenClaims(
            subject=payload["sub"],
            token_type=payload["type"],
            expires_at=payload["exp"],
            extra={key: value for key, value in payload.items() if key not in reserved},
        )
