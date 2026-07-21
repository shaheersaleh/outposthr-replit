"""Domain errors mapped to HTTP responses by the auth router."""


class AuthError(Exception):
    code = "authentication_failed"


class EmailAlreadyRegistered(AuthError):
    code = "email_already_registered"


class InvalidCredentials(AuthError):
    code = "invalid_credentials"


class InactiveUser(AuthError):
    code = "inactive_user"


class InvalidSession(AuthError):
    code = "invalid_session"


class OAuthFailure(AuthError):
    code = "oauth_failed"


class OAuthProviderUnavailable(AuthError):
    code = "oauth_provider_unavailable"
