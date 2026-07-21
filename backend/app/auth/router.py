"""FastAPI routes and protected-route dependency for the auth feature."""

import hmac
from dataclasses import dataclass
from typing import Annotated, Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, status
from fastapi.responses import RedirectResponse, Response

from .contracts import AuthUser, UserRepository
from .errors import (
    EmailAlreadyRegistered,
    InactiveUser,
    InvalidCredentials,
    InvalidSession,
    OAuthFailure,
    OAuthProviderUnavailable,
)
from .oauth import OAuthClient, build_oauth_clients
from .schemas import (
    AuthResponse,
    ErrorResponse,
    LoginRequest,
    MessageResponse,
    SignupRequest,
)
from .security import PasswordHasher, TokenCodec
from .service import AuthService
from .settings import AuthSettings

CurrentUserDependency = Callable[..., Awaitable[AuthUser]]


@dataclass(frozen=True, slots=True)
class AuthFeature:
    router: APIRouter
    require_user: CurrentUserDependency


def _error(status_code: int, detail: str, code: str) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"message": detail, "code": code}
    )


def _session_token(authorization: str | None, cookie: str | None) -> str:
    if cookie:
        return cookie
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.casefold() == "bearer" and value:
            return value
    raise InvalidSession


def _append_query(url: str, values: dict[str, str]) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(values)
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def create_auth_feature(
    *,
    users: UserRepository,
    settings: AuthSettings,
    oauth_clients: dict[str, OAuthClient] | None = None,
) -> AuthFeature:
    """Build auth routes without owning application setup or persistence."""

    tokens = TokenCodec(secret=settings.token_secret, issuer=settings.token_issuer)
    service = AuthService(
        users=users,
        password_hasher=PasswordHasher(),
        tokens=tokens,
        session_ttl_seconds=settings.session_ttl_seconds,
    )
    providers = oauth_clients or build_oauth_clients(
        google=settings.google, github=settings.github
    )
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    def set_session_cookie(response: Response, user: AuthUser) -> None:
        response.set_cookie(
            key=settings.session_cookie_name,
            value=service.create_session(user),
            max_age=settings.session_ttl_seconds,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            path="/",
        )

    async def require_user(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
        session_cookie: Annotated[
            str | None, Cookie(alias=settings.session_cookie_name)
        ] = None,
    ) -> AuthUser:
        try:
            user = await service.user_from_session(
                _session_token(authorization, session_cookie)
            )
            request.state.auth_user = user
            return user
        except (InvalidSession, InactiveUser) as exc:
            raise _error(
                status.HTTP_401_UNAUTHORIZED,
                "Authentication is required",
                exc.code,
            ) from exc

    @router.post(
        "/signup",
        response_model=AuthResponse,
        status_code=status.HTTP_201_CREATED,
        responses={409: {"model": ErrorResponse}},
    )
    async def signup(payload: SignupRequest, response: Response) -> AuthResponse:
        try:
            user = await service.signup(
                email=payload.email,
                full_name=payload.full_name,
                password=payload.password,
            )
        except EmailAlreadyRegistered as exc:
            raise _error(
                status.HTTP_409_CONFLICT,
                "An account with this email already exists",
                exc.code,
            ) from exc
        set_session_cookie(response, user)
        return AuthResponse.from_auth_user(user)

    @router.post(
        "/login",
        response_model=AuthResponse,
        responses={401: {"model": ErrorResponse}},
    )
    async def login(payload: LoginRequest, response: Response) -> AuthResponse:
        try:
            user = await service.login(email=payload.email, password=payload.password)
        except (InvalidCredentials, InactiveUser) as exc:
            raise _error(
                status.HTTP_401_UNAUTHORIZED,
                "Invalid email or password",
                exc.code,
            ) from exc
        set_session_cookie(response, user)
        return AuthResponse.from_auth_user(user)

    @router.get("/me", response_model=AuthResponse)
    async def me(user: Annotated[AuthUser, Depends(require_user)]) -> AuthResponse:
        return AuthResponse.from_auth_user(user)

    @router.post("/logout", response_model=MessageResponse)
    async def logout(response: Response) -> MessageResponse:
        response.delete_cookie(
            key=settings.session_cookie_name,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            path="/",
        )
        return MessageResponse(message="Signed out")

    @router.get("/providers")
    async def provider_status() -> dict[str, dict[str, bool]]:
        return {
            "providers": {
                "google": "google" in providers,
                "github": "github" in providers,
            }
        }

    @router.get("/oauth/{provider}", response_class=RedirectResponse)
    async def oauth_start(provider: str) -> RedirectResponse:
        client = providers.get(provider.casefold())
        if client is None:
            exc = OAuthProviderUnavailable
            raise _error(
                status.HTTP_404_NOT_FOUND,
                "OAuth provider is not configured",
                exc.code,
            )
        state_token = tokens.encode(
            subject=provider.casefold(),
            token_type="oauth_state",
            ttl_seconds=600,
        )
        response = RedirectResponse(client.authorization_url(state_token))
        response.set_cookie(
            key=settings.oauth_state_cookie_name,
            value=state_token,
            max_age=600,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            path="/api/auth/oauth",
        )
        return response

    @router.get("/oauth/{provider}/callback", response_class=RedirectResponse)
    async def oauth_callback(
        provider: str,
        code: str,
        state: str,
        request: Request,
    ) -> RedirectResponse:
        normalized_provider = provider.casefold()
        client = providers.get(normalized_provider)
        state_cookie = request.cookies.get(settings.oauth_state_cookie_name)
        try:
            if client is None:
                raise OAuthProviderUnavailable
            if state_cookie is None or not hmac.compare_digest(state_cookie, state):
                raise OAuthFailure("OAuth state mismatch")
            claims = tokens.decode(state, expected_type="oauth_state")
            if claims.subject != normalized_provider:
                raise OAuthFailure("OAuth provider mismatch")
            identity = await client.fetch_identity(code)
            user = await service.resolve_oauth_identity(identity)
        except (OAuthFailure, OAuthProviderUnavailable, InvalidSession) as exc:
            raise _error(
                status.HTTP_400_BAD_REQUEST,
                "OAuth sign-in could not be completed",
                exc.code,
            ) from exc

        response = RedirectResponse(
            _append_query(
                settings.frontend_oauth_success_url,
                {
                    "auth": "success",
                    "onboarding_complete": str(user.onboarding_complete).lower(),
                },
            )
        )
        set_session_cookie(response, user)
        response.delete_cookie(
            key=settings.oauth_state_cookie_name,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            path="/api/auth/oauth",
        )
        return response

    return AuthFeature(router=router, require_user=require_user)
