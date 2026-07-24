from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import Response
from urllib.parse import quote

from ..config import Settings, get_settings
from .integrations import (
    BambooHRIntegration,
    find_bamboohr_integration,
    normalize_bamboohr_company_domain,
    settings_for_bamboohr_integration,
    upsert_bamboohr_integration,
)
from .schemas import BambooHRIntegrationSetupRequest, DraftWritebackRequest, ScoreWeights
from .service import (
    BambooHRClient,
    candidates_for_job_for_settings,
    draft_writeback,
    jobs_for_settings,
    resume_file_for_application,
    resume_preview_page_for_application,
    resume_preview_pages_for_application,
    score_job_for_settings,
    workspace,
)


router = APIRouter(prefix="/outposthr", tags=["outposthr"])


async def resolve_outposthr_settings(
    request: Request,
    settings: Settings = Depends(get_settings),
    bamboohr_host: Annotated[
        str | None, Header(alias="X-OutpostHR-BambooHR-Host")
    ] = None,
) -> Settings:
    if settings.outposthr_integration_mode != "bamboohr":
        return settings

    request_domain = normalize_bamboohr_company_domain(bamboohr_host)
    env_domain = normalize_bamboohr_company_domain(settings.bamboohr_company_domain)
    has_env_credentials = bool(settings.bamboohr_company_domain and settings.bamboohr_api_key)

    if not request_domain:
        return settings

    pool = getattr(request.app.state, "db", None)
    if pool is not None:
        if not settings.outposthr_integration_secret:
            if has_env_credentials and request_domain == env_domain:
                return settings
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "outposthr_integration_secret_missing",
                    "message": (
                        "OUTPOSTHR_INTEGRATION_SECRET is required to decrypt "
                        "stored BambooHR integrations."
                    ),
                },
            )
        integration = await find_bamboohr_integration(
            pool,
            company_domain=request_domain,
            integration_secret=settings.outposthr_integration_secret,
        )
        if integration is not None:
            return settings_for_bamboohr_integration(settings, integration)

    if has_env_credentials and request_domain == env_domain:
        return settings

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "outposthr_integration_not_configured",
            "message": (
                "No active OutpostHR BambooHR integration is configured for "
                f"{request_domain}. Add this client in Supabase/Postgres before "
                "using the deployed extension."
            ),
        },
    )


def _requested_bamboohr_domain(
    payload_domain: str | None,
    header_domain: str | None,
) -> str:
    return normalize_bamboohr_company_domain(payload_domain) or normalize_bamboohr_company_domain(
        header_domain
    )


def _integration_database(request: Request):
    pool = getattr(request.app.state, "db", None)
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "outposthr_database_not_configured",
                "message": (
                    "OutpostHR needs DATABASE_URL configured before a BambooHR "
                    "workspace can be connected."
                ),
            },
        )
    return pool


def _integration_secret(settings: Settings) -> str:
    if not settings.outposthr_integration_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "outposthr_integration_secret_missing",
                "message": (
                    "OUTPOSTHR_INTEGRATION_SECRET is required before a BambooHR "
                    "workspace can be connected."
                ),
            },
        )
    return settings.outposthr_integration_secret


def _content_disposition(disposition: str, filename: str) -> str:
    safe_filename = filename.replace("\\", "_").replace('"', "'").split("/")[-1]
    safe_filename = safe_filename or "resume"
    return (
        f'{disposition}; filename="{safe_filename}"; '
        f"filename*=UTF-8''{quote(safe_filename)}"
    )


def _pdf_filename(filename: str) -> str:
    safe_filename = filename.replace("\\", "_").replace('"', "'").split("/")[-1]
    if not safe_filename:
        return "resume.pdf"
    stem, separator, extension = safe_filename.rpartition(".")
    if separator and extension.casefold() == "pdf":
        return safe_filename
    return f"{stem or safe_filename.rstrip('.')}.pdf"


def _bamboohr_status_error(exc: httpx.HTTPStatusError, action: str) -> HTTPException:
    response_status = exc.response.status_code
    if response_status == status.HTTP_401_UNAUTHORIZED:
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "bamboohr_unauthorized",
                "message": (
                    f"BambooHR rejected the configured API key while {action}. "
                    "Create a new BambooHR API key from a user who can access Hiring/ATS, "
                    "then save it on the matching OutpostHR BambooHR integration."
                ),
            },
        )
    if response_status == status.HTTP_403_FORBIDDEN:
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "bamboohr_forbidden",
                "message": (
                    f"BambooHR accepted the credentials but denied access while {action}. "
                    "The BambooHR user behind the API key needs Hiring/ATS permissions."
                ),
            },
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"BambooHR returned HTTP {response_status} while {action}.",
    )


@router.get("/integrations/bamboohr/current")
async def get_current_bamboohr_integration(
    request: Request,
    settings: Settings = Depends(get_settings),
    bamboohr_host: Annotated[
        str | None, Header(alias="X-OutpostHR-BambooHR-Host")
    ] = None,
):
    company_domain = normalize_bamboohr_company_domain(bamboohr_host)
    if not company_domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "bamboohr_domain_missing",
                "message": "Open OutpostHR from a BambooHR workspace to connect it.",
            },
        )

    env_domain = normalize_bamboohr_company_domain(settings.bamboohr_company_domain)
    if (
        settings.outposthr_integration_mode == "bamboohr"
        and settings.bamboohr_api_key
        and company_domain == env_domain
    ):
        return {"data": {"connected": True, "companyDomain": company_domain}}

    pool = getattr(request.app.state, "db", None)
    connected = False
    if pool is not None and settings.outposthr_integration_secret:
        connected = (
            await find_bamboohr_integration(
                pool,
                company_domain=company_domain,
                integration_secret=settings.outposthr_integration_secret,
            )
            is not None
        )

    return {"data": {"connected": connected, "companyDomain": company_domain}}


@router.post("/integrations/bamboohr", status_code=status.HTTP_201_CREATED)
async def connect_bamboohr_integration(
    payload: BambooHRIntegrationSetupRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    bamboohr_host: Annotated[
        str | None, Header(alias="X-OutpostHR-BambooHR-Host")
    ] = None,
):
    company_domain = _requested_bamboohr_domain(payload.company_domain, bamboohr_host)
    if not company_domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "bamboohr_domain_missing",
                "message": "Open OutpostHR from a BambooHR workspace to connect it.",
            },
        )

    integration = BambooHRIntegration(
        company_domain=company_domain,
        api_key=payload.api_key,
    )
    integration_settings = settings_for_bamboohr_integration(settings, integration)
    try:
        await BambooHRClient(integration_settings).get(
            "/api/v1/applicant_tracking/jobs",
            params={"statusGroups": "DRAFT_AND_OPEN"},
        )
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "validating the BambooHR API key") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "bamboohr_validation_failed",
                "message": (
                    "OutpostHR could not reach BambooHR for this workspace. "
                    "Check the BambooHR domain and try again."
                ),
            },
        ) from exc

    pool = _integration_database(request)
    secret = _integration_secret(settings)
    stored = await upsert_bamboohr_integration(
        pool,
        company_domain=company_domain,
        api_key=payload.api_key,
        integration_secret=secret,
    )
    return {
        "data": {
            "connected": True,
            "companyDomain": stored.company_domain,
        }
    }


@router.get("/workspace")
async def get_workspace(settings: Settings = Depends(resolve_outposthr_settings)):
    try:
        return {"data": await workspace(settings)}
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "loading the hiring workspace") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR. Check network access and company domain.",
        ) from exc


@router.get("/jobs")
async def get_jobs(settings: Settings = Depends(resolve_outposthr_settings)):
    try:
        return {"data": await jobs_for_settings(settings)}
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "loading BambooHR jobs") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR. Check network access and company domain.",
        ) from exc


@router.get("/jobs/{job_id}/candidates")
async def get_candidates(
    job_id: str, settings: Settings = Depends(resolve_outposthr_settings)
):
    try:
        job, candidates = await candidates_for_job_for_settings(job_id, settings)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "loading BambooHR applications") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR. Check network access and company domain.",
        ) from exc
    return {"data": {"job": job, "candidates": candidates}}


@router.post("/jobs/{job_id}/score")
async def score_candidates(
    job_id: str,
    weights: ScoreWeights | None = None,
    settings: Settings = Depends(resolve_outposthr_settings),
):
    try:
        return {
            "data": await score_job_for_settings(
                job_id,
                settings,
                scoring_weights=weights.model_dump() if weights else None,
            )
        }
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "ranking BambooHR applications") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR. Check network access and company domain.",
        ) from exc


@router.get("/applications/{application_id}/resume")
async def get_application_resume(
    application_id: str, settings: Settings = Depends(resolve_outposthr_settings)
):
    try:
        content, content_type, filename = await resume_file_for_application(
            application_id, settings
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No resume attachment was available for this application.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "fetching the resume") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR while fetching the resume.",
        ) from exc

    return Response(
        content=content,
        media_type=content_type or "application/octet-stream",
        headers={"Content-Disposition": _content_disposition("inline", filename)},
    )


@router.get("/applications/{application_id}/resume/download")
async def download_application_resume(
    application_id: str, settings: Settings = Depends(resolve_outposthr_settings)
):
    try:
        content, _, filename = await resume_file_for_application(
            application_id, settings
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No resume attachment was available for this application.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "fetching the resume download") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR while fetching the resume.",
        ) from exc

    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition("attachment", _pdf_filename(filename))},
    )


@router.get("/applications/{application_id}/resume/pages")
async def get_application_resume_pages(
    application_id: str, settings: Settings = Depends(resolve_outposthr_settings)
):
    try:
        return {
            "data": await resume_preview_pages_for_application(application_id, settings)
        }
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No resume attachment was available for this application.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "rendering resume preview pages") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR while fetching the resume.",
        ) from exc


@router.get("/applications/{application_id}/resume/pages/{page_number}")
async def get_application_resume_page(
    application_id: str,
    page_number: int,
    settings: Settings = Depends(resolve_outposthr_settings),
):
    try:
        content, content_type = await resume_preview_page_for_application(
            application_id, page_number, settings
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No resume preview page was available for this application.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise _bamboohr_status_error(exc, "rendering a resume preview page") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR while fetching the resume.",
        ) from exc

    return Response(content=content, media_type=content_type)


@router.post("/writebacks/drafts", status_code=status.HTTP_201_CREATED)
async def create_draft_writeback(request: DraftWritebackRequest):
    return {"data": draft_writeback(request)}
