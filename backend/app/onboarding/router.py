from fastapi import APIRouter

from ..auth.router import CurrentUserDependency


def create_router(require_user: CurrentUserDependency) -> APIRouter:
    return APIRouter(prefix="/onboarding/resumes", tags=["onboarding"])
