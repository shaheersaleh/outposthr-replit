from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..auth.contracts import AuthUser
from ..auth.router import CurrentUserDependency
from ..database import get_connection
from ..errors import AppError, not_found
from ..models import (
    ProfileFactCreate,
    ProfileFactType,
    ProfileFactUpdate,
    normalize_personal_fact_label,
)


Connection = Annotated[AsyncConnection, Depends(get_connection)]

FACT_PROJECTION = """
  id, user_id AS "userId", fact_type AS "factType", label, value, source,
  source_reference AS "sourceReference", is_verified AS "isVerified",
  sort_order AS "sortOrder", valid_from AS "validFrom", valid_to AS "validTo",
  created_at AS "createdAt", updated_at AS "updatedAt"
"""

FACT_VALIDATION_PROJECTION = """
  fact_type, label, value, source, source_reference, is_verified,
  sort_order, valid_from, valid_to
"""


def create_router(require_user: CurrentUserDependency) -> APIRouter:
    router = APIRouter(prefix="/users", tags=["profile facts"])
    CurrentUser = Annotated[AuthUser, Depends(require_user)]

    def ensure_owner(user_id: UUID, current_user: AuthUser) -> None:
        if user_id != current_user.id:
            raise AppError(
                403,
                "forbidden",
                "This resource belongs to another user.",
            )

    async def ensure_unique_personal_fact(
        user_id: UUID,
        label: str,
        connection: AsyncConnection,
        *,
        exclude_fact_id: UUID | None = None,
    ) -> None:
        normalized_label = normalize_personal_fact_label(label)
        if normalized_label == "full name":
            raise AppError(
                409,
                "personal_fact_duplicate",
                "Full name is already stored on the account profile.",
            )
        cursor = await connection.execute(
            """
            SELECT id, label
            FROM profile_facts
            WHERE user_id = %s AND fact_type = 'personal'
            """,
            (user_id,),
        )
        for fact in await cursor.fetchall():
            if exclude_fact_id is not None and fact["id"] == exclude_fact_id:
                continue
            if normalize_personal_fact_label(fact["label"]) == normalized_label:
                raise AppError(
                    409,
                    "personal_fact_duplicate",
                    f"{label} is already saved in personal information.",
                )

    @router.get("/{user_id}/profile-facts")
    async def list_profile_facts(
        user_id: UUID,
        connection: Connection,
        current_user: CurrentUser,
        fact_type: ProfileFactType | None = Query(default=None, alias="factType"),
    ):
        ensure_owner(user_id, current_user)
        parameters = [user_id]
        type_filter = ""
        if fact_type:
            type_filter = "AND fact_type = %s"
            parameters.append(fact_type.value)
        cursor = await connection.execute(
            f"SELECT {FACT_PROJECTION} FROM profile_facts WHERE user_id = %s "
            f"{type_filter} ORDER BY fact_type, sort_order, created_at",
            parameters,
        )
        return {"data": await cursor.fetchall()}

    @router.post("/{user_id}/profile-facts", status_code=status.HTTP_201_CREATED)
    async def create_profile_fact(
        user_id: UUID,
        body: ProfileFactCreate,
        connection: Connection,
        current_user: CurrentUser,
    ):
        ensure_owner(user_id, current_user)
        if body.fact_type == ProfileFactType.personal:
            await ensure_unique_personal_fact(user_id, body.label, connection)
        cursor = await connection.execute(
            f"""
            INSERT INTO profile_facts (
              user_id, fact_type, label, value, source, source_reference,
              is_verified, sort_order, valid_from, valid_to
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {FACT_PROJECTION}
            """,
            (
                user_id,
                body.fact_type.value,
                body.label,
                Jsonb(body.value),
                body.source.value,
                body.source_reference,
                body.is_verified,
                body.sort_order,
                body.valid_from,
                body.valid_to,
            ),
        )
        return {"data": await cursor.fetchone()}

    @router.get("/{user_id}/profile-facts/{fact_id}")
    async def get_profile_fact(
        user_id: UUID,
        fact_id: UUID,
        connection: Connection,
        current_user: CurrentUser,
    ):
        ensure_owner(user_id, current_user)
        cursor = await connection.execute(
            f"SELECT {FACT_PROJECTION} FROM profile_facts "
            "WHERE id = %s AND user_id = %s",
            (fact_id, user_id),
        )
        fact = await cursor.fetchone()
        if not fact:
            raise not_found("Profile fact")
        return {"data": fact}

    @router.patch("/{user_id}/profile-facts/{fact_id}")
    async def update_profile_fact(
        user_id: UUID,
        fact_id: UUID,
        body: ProfileFactUpdate,
        connection: Connection,
        current_user: CurrentUser,
    ):
        ensure_owner(user_id, current_user)
        if not body.model_fields_set:
            raise AppError(
                400,
                "empty_update",
                "Supply at least one profile fact field to update.",
            )

        cursor = await connection.execute(
            f"SELECT {FACT_VALIDATION_PROJECTION} FROM profile_facts "
            "WHERE id = %s AND user_id = %s FOR UPDATE",
            (fact_id, user_id),
        )
        current = await cursor.fetchone()
        if not current:
            raise not_found("Profile fact")

        candidate_data = dict(current)
        candidate_data.update(body.model_dump(exclude_unset=True))
        candidate = ProfileFactCreate.model_validate(candidate_data)
        if candidate.fact_type == ProfileFactType.personal:
            await ensure_unique_personal_fact(
                user_id,
                candidate.label,
                connection,
                exclude_fact_id=fact_id,
            )

        updated = await connection.execute(
            f"""
            UPDATE profile_facts SET
              label = %s,
              value = %s,
              source = %s,
              source_reference = %s,
              is_verified = %s,
              sort_order = %s,
              valid_from = %s,
              valid_to = %s
            WHERE id = %s AND user_id = %s
            RETURNING {FACT_PROJECTION}
            """,
            (
                candidate.label,
                Jsonb(candidate.value),
                candidate.source.value,
                candidate.source_reference,
                candidate.is_verified,
                candidate.sort_order,
                candidate.valid_from,
                candidate.valid_to,
                fact_id,
                user_id,
            ),
        )
        return {"data": await updated.fetchone()}

    @router.delete(
        "/{user_id}/profile-facts/{fact_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def delete_profile_fact(
        user_id: UUID,
        fact_id: UUID,
        connection: Connection,
        current_user: CurrentUser,
    ):
        ensure_owner(user_id, current_user)
        cursor = await connection.execute(
            "DELETE FROM profile_facts WHERE id = %s AND user_id = %s RETURNING id",
            (fact_id, user_id),
        )
        if not await cursor.fetchone():
            raise not_found("Profile fact")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
