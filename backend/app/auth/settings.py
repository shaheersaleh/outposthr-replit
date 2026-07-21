"""Auth-specific settings supplied by the foundation configuration layer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OAuthProviderSettings:
    client_id: str
    client_secret: str
    redirect_uri: str


@dataclass(frozen=True, slots=True)
class AuthSettings:
    token_secret: str
    token_issuer: str = "outpost-api"
    session_ttl_seconds: int = 60 * 60 * 24 * 7
    session_cookie_name: str = "outpost_session"
    oauth_state_cookie_name: str = "outpost_oauth_state"
    secure_cookies: bool = True
    frontend_oauth_success_url: str = "http://localhost:3000/auth/callback"
    google: OAuthProviderSettings | None = None
    github: OAuthProviderSettings | None = None
