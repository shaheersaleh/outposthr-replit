"""Google and GitHub OAuth clients using authorization-code flow."""

from __future__ import annotations

import asyncio
import json
import ssl
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import certifi

from .contracts import OAuthIdentity
from .errors import OAuthFailure
from .settings import OAuthProviderSettings


class OAuthClient(Protocol):
    def authorization_url(self, state: str) -> str: ...

    async def fetch_identity(self, code: str) -> OAuthIdentity: ...


OAUTH_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def _request_json(
    url: str,
    *,
    method: str = "GET",
    form: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any] | list[dict[str, Any]]:
    request_headers = {"Accept": "application/json", **(headers or {})}
    body = urlencode(form).encode() if form is not None else None
    if form is not None:
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(  # noqa: S310 - provider URLs are fixed by each OAuth client
            request,
            timeout=15,
            context=OAUTH_SSL_CONTEXT,
        ) as response:
            return json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise OAuthFailure("OAuth provider request failed") from exc


@dataclass(frozen=True, slots=True)
class GoogleOAuthClient:
    settings: OAuthProviderSettings

    def authorization_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self.settings.client_id,
                "redirect_uri": self.settings.redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "prompt": "select_account",
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{query}"

    async def fetch_identity(self, code: str) -> OAuthIdentity:
        token = await asyncio.to_thread(
            _request_json,
            "https://oauth2.googleapis.com/token",
            method="POST",
            form={
                "client_id": self.settings.client_id,
                "client_secret": self.settings.client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": self.settings.redirect_uri,
            },
        )
        if not isinstance(token, dict) or not isinstance(
            token.get("access_token"), str
        ):
            raise OAuthFailure("Google did not return an access token")

        profile = await asyncio.to_thread(
            _request_json,
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {token['access_token']}"},
        )
        if (
            not isinstance(profile, dict)
            or profile.get("email_verified") is not True
            or not isinstance(profile.get("sub"), str)
            or not isinstance(profile.get("email"), str)
        ):
            raise OAuthFailure("Google account has no verified email")
        return OAuthIdentity(
            provider="google",
            provider_account_id=profile["sub"],
            email=profile["email"],
            full_name=str(profile.get("name") or profile["email"].split("@", 1)[0]),
        )


@dataclass(frozen=True, slots=True)
class GitHubOAuthClient:
    settings: OAuthProviderSettings

    def authorization_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self.settings.client_id,
                "redirect_uri": self.settings.redirect_uri,
                "scope": "read:user user:email",
                "state": state,
            }
        )
        return f"https://github.com/login/oauth/authorize?{query}"

    async def fetch_identity(self, code: str) -> OAuthIdentity:
        token = await asyncio.to_thread(
            _request_json,
            "https://github.com/login/oauth/access_token",
            method="POST",
            form={
                "client_id": self.settings.client_id,
                "client_secret": self.settings.client_secret,
                "code": code,
                "redirect_uri": self.settings.redirect_uri,
            },
        )
        if not isinstance(token, dict) or not isinstance(
            token.get("access_token"), str
        ):
            raise OAuthFailure("GitHub did not return an access token")

        headers = {
            "Authorization": f"Bearer {token['access_token']}",
            "User-Agent": "outpost-api",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        profile, emails = await asyncio.gather(
            asyncio.to_thread(
                _request_json, "https://api.github.com/user", headers=headers
            ),
            asyncio.to_thread(
                _request_json, "https://api.github.com/user/emails", headers=headers
            ),
        )
        if not isinstance(profile, dict) or profile.get("id") is None:
            raise OAuthFailure("GitHub did not return an account identity")
        if not isinstance(emails, list):
            raise OAuthFailure("GitHub did not return account emails")
        verified = [
            item
            for item in emails
            if item.get("verified") is True and isinstance(item.get("email"), str)
        ]
        selected = next((item for item in verified if item.get("primary")), None)
        selected = selected or (verified[0] if verified else None)
        if selected is None:
            raise OAuthFailure("GitHub account has no verified email")
        return OAuthIdentity(
            provider="github",
            provider_account_id=str(profile["id"]),
            email=selected["email"],
            full_name=str(
                profile.get("name")
                or profile.get("login")
                or selected["email"].split("@", 1)[0]
            ),
        )


def build_oauth_clients(
    *, google: OAuthProviderSettings | None, github: OAuthProviderSettings | None
) -> dict[str, OAuthClient]:
    clients: dict[str, OAuthClient] = {}
    if google is not None:
        clients["google"] = GoogleOAuthClient(google)
    if github is not None:
        clients["github"] = GitHubOAuthClient(github)
    return clients
