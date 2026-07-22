from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from urllib.parse import quote

from ..config import Settings, get_settings
from .schemas import DraftWritebackRequest, ScoreWeights
from .service import (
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
                    "put it in BAMBOOHR_API_KEY, keep BAMBOOHR_COMPANY_DOMAIN=ceoultras, "
                    "then restart the backend."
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


@router.get("/workspace")
async def get_workspace(settings: Settings = Depends(get_settings)):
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
async def get_jobs(settings: Settings = Depends(get_settings)):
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
async def get_candidates(job_id: str, settings: Settings = Depends(get_settings)):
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
    settings: Settings = Depends(get_settings),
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
    application_id: str, settings: Settings = Depends(get_settings)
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
    application_id: str, settings: Settings = Depends(get_settings)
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
    application_id: str, settings: Settings = Depends(get_settings)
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
    application_id: str, page_number: int, settings: Settings = Depends(get_settings)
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
