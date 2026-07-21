"""Helpers for accessing the user resolved by the router-level auth dependency."""

from uuid import UUID

from fastapi import HTTPException, Request, status

from .contracts import AuthUser


def current_user(request: Request) -> AuthUser:
    user = getattr(request.state, "auth_user", None)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Authentication is required", "code": "invalid_session"},
        )
    return user


def require_current_user_id(request: Request, user_id: UUID) -> AuthUser:
    user = current_user(request)
    if user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "This resource belongs to another user", "code": "forbidden"},
        )
    return user
