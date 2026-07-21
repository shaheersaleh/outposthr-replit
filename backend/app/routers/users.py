from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from psycopg import AsyncConnection

from ..database import get_connection
from ..auth.context import require_current_user_id
from ..errors import AppError, not_found
from ..models import UserCreate


router = APIRouter(prefix="/users", tags=["users"])
Connection = Annotated[AsyncConnection, Depends(get_connection)]

USER_PROJECTION = """
  id, email, full_name AS "fullName", auth_provider AS "authProvider", status,
  timezone, onboarding_completed_at AS "onboardingCompletedAt", settings,
  (profile_photo IS NOT NULL) AS "hasProfilePhoto",
  profile_photo_updated_at AS "profilePhotoUpdatedAt",
  created_at AS "createdAt", updated_at AS "updatedAt"
"""

PROFILE_PHOTO_MAX_BYTES = 2 * 1024 * 1024
ProfilePhotoUpload = Annotated[UploadFile, File(description="JPEG, PNG, or WebP profile photo")]


def detect_profile_photo_content_type(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def profile_photo_metadata(has_photo: bool, updated_at=None) -> dict:
    return {
        "hasProfilePhoto": has_photo,
        "profilePhotoUpdatedAt": updated_at,
    }


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, connection: Connection):
    cursor = await connection.execute(
        f"INSERT INTO users (email, full_name, timezone) VALUES (%s, %s, %s) RETURNING {USER_PROJECTION}",
        (str(body.email), body.full_name, body.timezone),
    )
    return {"data": await cursor.fetchone()}


@router.get("/{user_id}")
async def get_user(user_id: UUID, connection: Connection, request: Request):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        f"SELECT {USER_PROJECTION} FROM users WHERE id = %s AND deleted_at IS NULL",
        (user_id,),
    )
    user = await cursor.fetchone()
    if not user:
        raise not_found("User")
    return {"data": user}


@router.patch("/{user_id}/onboarding")
async def complete_onboarding(user_id: UUID, connection: Connection, request: Request):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        f"""
        UPDATE users
        SET onboarding_completed_at = coalesce(onboarding_completed_at, now())
        WHERE id = %s AND deleted_at IS NULL
        RETURNING {USER_PROJECTION}
        """,
        (user_id,),
    )
    user = await cursor.fetchone()
    if not user:
        raise not_found("User")
    return {"data": user}


@router.put("/{user_id}/profile-photo")
async def upload_profile_photo(
    user_id: UUID,
    photo: ProfilePhotoUpload,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    content = await photo.read(PROFILE_PHOTO_MAX_BYTES + 1)
    if not content:
        raise AppError(400, "empty_profile_photo", "Choose a non-empty profile photo.")
    if len(content) > PROFILE_PHOTO_MAX_BYTES:
        raise AppError(413, "profile_photo_too_large", "Profile photo must be 2 MB or smaller.")

    detected_type = detect_profile_photo_content_type(content)
    declared_type = (photo.content_type or "").lower()
    if declared_type == "image/jpg":
        declared_type = "image/jpeg"
    if detected_type is None or declared_type != detected_type:
        raise AppError(
            400,
            "invalid_profile_photo",
            "Choose a valid JPEG, PNG, or WebP image.",
        )

    cursor = await connection.execute(
        """
        UPDATE users
        SET profile_photo = %s,
            profile_photo_content_type = %s,
            profile_photo_updated_at = now(),
            updated_at = now()
        WHERE id = %s AND deleted_at IS NULL
        RETURNING profile_photo_updated_at
        """,
        (content, detected_type, user_id),
    )
    user = await cursor.fetchone()
    if not user:
        raise not_found("User")
    return {"data": profile_photo_metadata(True, user["profile_photo_updated_at"])}


@router.get("/{user_id}/profile-photo")
async def get_profile_photo(user_id: UUID, connection: Connection, request: Request):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        SELECT profile_photo, profile_photo_content_type
        FROM users
        WHERE id = %s AND deleted_at IS NULL
        """,
        (user_id,),
    )
    user = await cursor.fetchone()
    if not user or user["profile_photo"] is None:
        raise not_found("Profile photo")
    return Response(
        content=bytes(user["profile_photo"]),
        media_type=user["profile_photo_content_type"],
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.delete("/{user_id}/profile-photo")
async def remove_profile_photo(user_id: UUID, connection: Connection, request: Request):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        UPDATE users
        SET profile_photo = NULL,
            profile_photo_content_type = NULL,
            profile_photo_updated_at = NULL,
            updated_at = now()
        WHERE id = %s AND deleted_at IS NULL
        RETURNING id
        """,
        (user_id,),
    )
    user = await cursor.fetchone()
    if not user:
        raise not_found("User")
    return {"data": profile_photo_metadata(False)}
