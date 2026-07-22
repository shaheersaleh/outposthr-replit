from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response

from ..config import Settings, get_settings
from .schemas import DraftWritebackRequest
from .service import (
    candidates_for_job_for_settings,
    draft_writeback,
    jobs_for_settings,
    resume_file_for_application,
    score_job_for_settings,
    workspace,
)


router = APIRouter(prefix="/outposthr", tags=["outposthr"])


@router.get("/workspace")
async def get_workspace(settings: Settings = Depends(get_settings)):
    try:
        return {"data": await workspace(settings)}
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"BambooHR returned HTTP {exc.response.status_code}. Check credentials, company domain, and ATS permissions.",
        ) from exc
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
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"BambooHR returned HTTP {exc.response.status_code}. Check credentials, company domain, and ATS permissions.",
        ) from exc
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
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"BambooHR returned HTTP {exc.response.status_code}. Check credentials, company domain, and ATS permissions.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR. Check network access and company domain.",
        ) from exc
    return {"data": {"job": job, "candidates": candidates}}


@router.post("/jobs/{job_id}/score")
async def score_candidates(job_id: str, settings: Settings = Depends(get_settings)):
    try:
        return {"data": await score_job_for_settings(job_id, settings)}
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"BambooHR returned HTTP {exc.response.status_code}. Check credentials, company domain, and ATS permissions.",
        ) from exc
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
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"BambooHR returned HTTP {exc.response.status_code} while fetching the resume.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OutpostHR could not reach BambooHR while fetching the resume.",
        ) from exc

    return Response(
        content=content,
        media_type=content_type or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/writebacks/drafts", status_code=status.HTTP_201_CREATED)
async def create_draft_writeback(request: DraftWritebackRequest):
    return {"data": draft_writeback(request)}
