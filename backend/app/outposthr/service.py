from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4
import zipfile
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from ..config import Settings
from ..fit_scoring.agent import FitScoringConfigurationError, assess_fit
from ..fit_scoring.schemas import FitAssessment, final_score
from ..onboarding.agent import parse_resume_with_agent
from ..onboarding.parser import extract_pdf_text_result
from ..onboarding.schemas import ProfileDraft
from ..pdf_rendering import render_pdf_pages_to_png
from .schemas import (
    BambooHREndpoint,
    BambooHRJob,
    CandidateSignal,
    CandidateAnalysis,
    CandidateApplication,
    DimensionScore,
    DraftWritebackRecord,
    DraftWritebackRequest,
    JobRequirement,
    OutpostHRWorkspace,
    RequirementAssessment,
    ScoreRun,
)


@dataclass(frozen=True)
class CandidateComparisonText:
    text: str
    source: str
    status: str
    note: str
    raw_text: str = ""
    parsed_draft: dict[str, Any] | None = None


BAMBOOHR_ATS_ENDPOINTS = [
    BambooHREndpoint(
        purpose="List BambooHR job openings for the Hiring page.",
        method="GET",
        path="/api/v1/applicant_tracking/jobs",
        scope="hiring:applications",
    ),
    BambooHREndpoint(
        purpose="Fetch applications for one job opening.",
        method="GET",
        path="/api/v1/applicant_tracking/applications?jobId={jobId}",
        scope="hiring:applications",
    ),
    BambooHREndpoint(
        purpose="Fetch full application detail, including resumeFileId and attachments.",
        method="GET",
        path="/api/v1/applicant_tracking/applications/{applicationId}",
        scope="hiring:applications",
    ),
    BambooHREndpoint(
        purpose="Download the resume file referenced by BambooHR application detail.",
        method="GET",
        path="/api/v1/files/{resumeFileId}",
        scope="company_file",
    ),
    BambooHREndpoint(
        purpose="Fetch public BambooHR careers JSON with full job description when the posting is public.",
        method="GET",
        path="/careers/{jobId}/detail",
        scope="public",
    ),
    BambooHREndpoint(
        purpose="Fetch company applicant statuses for recommendations.",
        method="GET",
        path="/api/v1/applicant_tracking/statuses",
        scope="hiring:applications",
    ),
    BambooHREndpoint(
        purpose="Stage a confirmed status update after HR approval.",
        method="POST",
        path="/api/v1/applicant_tracking/applications/{applicationId}/status",
        scope="hiring:applications.write",
    ),
]


DEMO_JOBS = [
    BambooHRJob(
        id="job-ats-1042",
        bamboo_job_id=1042,
        title="Senior People Operations Partner",
        department="People",
        location="Remote - US",
        status="Open",
        hiring_lead="Maya Chen",
        posted_at=datetime(2026, 7, 2, 14, 30, tzinfo=timezone.utc),
        candidate_count=6,
        new_candidate_count=3,
        posting_url="",
        description=(
            "Own HR operations programs across onboarding, employee relations, "
            "people analytics, manager enablement, and compliance workflows."
        ),
        requirements=[
            JobRequirement(label="7+ years in people operations or HRBP roles", keywords=["people operations", "hrbp", "employee relations"]),
            JobRequirement(label="BambooHR or HRIS administration", keywords=["bamboohr", "hris"]),
            JobRequirement(label="People analytics and reporting", keywords=["analytics", "reporting", "dashboard"]),
            JobRequirement(label="Manager coaching and employee relations", keywords=["manager", "coaching", "employee relations"]),
            JobRequirement(label="Employment compliance workflows", keywords=["compliance", "policy"], importance="preferred"),
        ],
    ),
    BambooHRJob(
        id="job-ats-1088",
        bamboo_job_id=1088,
        title="Technical Recruiter",
        department="Talent",
        location="Hybrid - Austin",
        status="Open",
        hiring_lead="Nora Patel",
        posted_at=datetime(2026, 7, 10, 16, 0, tzinfo=timezone.utc),
        candidate_count=12,
        new_candidate_count=5,
        posting_url="",
        description=(
            "Run full-cycle technical recruiting for engineering, product, and "
            "data teams with strong candidate experience and pipeline reporting."
        ),
        requirements=[
            JobRequirement(label="Full-cycle technical recruiting", keywords=["technical recruiting", "full-cycle", "engineering"]),
            JobRequirement(label="Structured interviews and scorecards", keywords=["structured interview", "scorecard"]),
            JobRequirement(label="Sourcing and pipeline health reporting", keywords=["sourcing", "pipeline", "reporting"]),
            JobRequirement(label="ATS hygiene and stakeholder updates", keywords=["ats", "stakeholder", "hiring manager"]),
        ],
    ),
]


DEMO_CANDIDATES = [
    CandidateApplication(
        id="app-7201",
        bamboo_application_id=7201,
        bamboo_candidate_id=3381,
        job_id="job-ats-1042",
        candidate_name="Avery Morgan",
        email="avery.morgan@example.com",
        source="LinkedIn",
        status="New",
        rating=5,
        applied_at=datetime(2026, 7, 18, 9, 15, tzinfo=timezone.utc),
        resume_text=(
            "People Operations Lead with eight years of HRBP, employee relations, "
            "BambooHR administration, onboarding automation, manager coaching, "
            "people analytics dashboards, and compliance policy rollout experience."
        ),
        resume_text_source="demo_resume",
        resume_parse_status="parsed",
        resume_parse_note="Demo candidate includes seeded resume text.",
        signals=[
            {"source": "assessment", "label": "Case exercise", "value": "91/100, strong process design", "sentiment": "positive"},
            {"source": "interview", "label": "Recruiter screen", "value": "Clear examples of manager coaching", "sentiment": "positive"},
        ],
    ),
    CandidateApplication(
        id="app-7202",
        bamboo_application_id=7202,
        bamboo_candidate_id=3382,
        job_id="job-ats-1042",
        candidate_name="Jordan Lee",
        email="jordan.lee@example.com",
        source="Indeed",
        status="Phone Screen",
        rating=3,
        applied_at=datetime(2026, 7, 17, 13, 5, tzinfo=timezone.utc),
        resume_text=(
            "HR Generalist with five years across onboarding, benefits, payroll "
            "coordination, employee support, and HRIS data cleanup. Built monthly "
            "reports for leadership."
        ),
        resume_text_source="demo_resume",
        resume_parse_status="parsed",
        resume_parse_note="Demo candidate includes seeded resume text.",
        signals=[
            {"source": "comment", "label": "Hiring lead note", "value": "Good operator, may be light on senior ER depth", "sentiment": "concern"},
        ],
    ),
    CandidateApplication(
        id="app-7203",
        bamboo_application_id=7203,
        bamboo_candidate_id=3383,
        job_id="job-ats-1042",
        candidate_name="Samira Khan",
        email="samira.khan@example.com",
        source="Referral",
        status="New",
        rating=4,
        applied_at=datetime(2026, 7, 19, 11, 42, tzinfo=timezone.utc),
        resume_text=(
            "HR analytics manager focused on reporting, headcount planning, "
            "engagement surveys, and compliance dashboards. Partnered with HRBPs "
            "on workforce planning but limited direct employee relations ownership."
        ),
        resume_text_source="demo_resume",
        resume_parse_status="parsed",
        resume_parse_note="Demo candidate includes seeded resume text.",
        signals=[
            {"source": "assessment", "label": "Analytics task", "value": "Excellent reporting judgment", "sentiment": "positive"},
        ],
    ),
    CandidateApplication(
        id="app-8301",
        bamboo_application_id=8301,
        bamboo_candidate_id=4101,
        job_id="job-ats-1088",
        candidate_name="Riley Stone",
        email="riley.stone@example.com",
        source="Greenhouse import",
        status="New",
        rating=5,
        applied_at=datetime(2026, 7, 20, 10, 20, tzinfo=timezone.utc),
        resume_text=(
            "Technical recruiter with six years of full-cycle engineering hiring, "
            "structured scorecards, sourcing campaigns, ATS hygiene, and weekly "
            "pipeline reporting for hiring managers."
        ),
        resume_text_source="demo_resume",
        resume_parse_status="parsed",
        resume_parse_note="Demo candidate includes seeded resume text.",
        signals=[
            {"source": "interview", "label": "Recruiter screen", "value": "Strong calibration language", "sentiment": "positive"},
        ],
    ),
]


WRITEBACKS: list[DraftWritebackRecord] = []
CACHE_DIR = Path(__file__).resolve().parents[2] / ".outposthr-cache"
CANDIDATE_CACHE_FILE = CACHE_DIR / "ranked-candidates.json"
CANDIDATE_CACHE_META_FILE = CACHE_DIR / "ranked-candidates.meta.json"
RESUME_CACHE_DIR = CACHE_DIR / "resumes"
OUTPOSTHR_SCORING_VERSION = "outposthr-fit-v6"


async def workspace(settings: Settings | None = None) -> OutpostHRWorkspace:
    if settings and settings.outposthr_integration_mode == "bamboohr":
        return await bamboohr_workspace(settings)
    return demo_workspace()


def demo_workspace() -> OutpostHRWorkspace:
    scored = [score_candidate(candidate, job_for_candidate(candidate)) for candidate in DEMO_CANDIDATES]
    return OutpostHRWorkspace(
        integration_mode="demo",
        design_principle="Enhance BambooHR Hiring in place; do not ask HR to manage a separate daily dashboard.",
        bamboohr_endpoints=BAMBOOHR_ATS_ENDPOINTS,
        jobs=DEMO_JOBS,
        candidates=scored,
        writebacks=WRITEBACKS,
    )


async def bamboohr_workspace(settings: Settings) -> OutpostHRWorkspace:
    jobs = await bamboohr_jobs(settings)
    jobs_by_id = {job.id: job for job in jobs}
    cached_candidates = [
        score_candidate(candidate, jobs_by_id[candidate.job_id])
        for candidate in _read_candidate_cache()
        if candidate.job_id in jobs_by_id
    ]

    return OutpostHRWorkspace(
        integration_mode="bamboohr",
        design_principle="Enhance BambooHR Hiring in place; do not ask HR to manage a separate daily dashboard.",
        bamboohr_endpoints=BAMBOOHR_ATS_ENDPOINTS,
        jobs=jobs,
        candidates=_rank_candidates(cached_candidates),
        writebacks=WRITEBACKS,
    )


async def jobs_for_settings(settings: Settings | None = None) -> list[BambooHRJob]:
    if settings and settings.outposthr_integration_mode == "bamboohr":
        return await bamboohr_jobs(settings)
    return DEMO_JOBS


async def bamboohr_jobs(settings: Settings) -> list[BambooHRJob]:
    client = BambooHRClient(settings)
    jobs_payload = await client.get(
        "/api/v1/applicant_tracking/jobs",
        params={"statusGroups": "DRAFT_AND_OPEN"},
    )
    jobs: list[BambooHRJob] = []
    for item in _ensure_list(jobs_payload):
        detail = await client.public_job_detail(int(item.get("id") or 0))
        jobs.append(_job_from_bamboohr(item, detail))
    return jobs


def job_for_candidate(candidate: CandidateApplication) -> BambooHRJob:
    return next(job for job in DEMO_JOBS if job.id == candidate.job_id)


def candidates_for_job(
    job_id: str, scoring_weights: dict[str, int] | None = None
) -> list[CandidateApplication]:
    job = get_job(job_id)
    candidates = [
        score_candidate(candidate, job, scoring_weights=scoring_weights)
        for candidate in DEMO_CANDIDATES
        if candidate.job_id == job_id
    ]
    return _rank_candidates(candidates)


async def candidates_for_job_for_settings(
    job_id: str,
    settings: Settings | None = None,
    *,
    force_refresh: bool = False,
    scoring_weights: dict[str, int] | None = None,
) -> tuple[BambooHRJob, list[CandidateApplication]]:
    if settings and settings.outposthr_integration_mode == "bamboohr":
        jobs = await bamboohr_jobs(settings)
        job = next((item for item in jobs if item.id == job_id), None)
        if not job:
            raise KeyError(job_id)
        cached = [candidate for candidate in _read_candidate_cache() if candidate.job_id == job_id]
        if cached and not force_refresh:
            if scoring_weights:
                cached = [
                    score_candidate(candidate, job, scoring_weights=scoring_weights)
                    for candidate in cached
                ]
            return job, _rank_candidates(cached)
        return job, await bamboohr_candidates_for_job(
            settings, job, scoring_weights=scoring_weights
        )

    job = get_job(job_id)
    return job, candidates_for_job(job_id, scoring_weights=scoring_weights)


async def bamboohr_candidates_for_job(
    settings: Settings,
    job: BambooHRJob,
    scoring_weights: dict[str, int] | None = None,
) -> list[CandidateApplication]:
    client = BambooHRClient(settings)
    apps_payload = await client.get(
        "/api/v1/applicant_tracking/applications",
        params={"jobId": job.bamboo_job_id, "applicationStatus": "ALL"},
    )
    applications: list[CandidateApplication] = []
    for summary in _ensure_list(apps_payload):
        if not summary.get("id"):
            continue
        detail = await client.get(f"/api/v1/applicant_tracking/applications/{summary['id']}")
        applicant = _applicant_from_bamboohr(summary, detail)
        comparison_text = _candidate_comparison_text(detail, applicant)
        if comparison_text.status != "parsed":
            downloaded_text = await client.resume_text_from_application(detail, applicant)
            if downloaded_text.status == "parsed" or (
                comparison_text.status == "missing"
                and downloaded_text.status == "failed"
            ):
                comparison_text = downloaded_text
        comparison_text = await _agent_parsed_comparison_text(comparison_text)
        candidate = _candidate_from_bamboohr(
            summary,
            detail,
            job,
            applicant=applicant,
            comparison_text=comparison_text,
        )
        applications.append(
            await score_candidate_for_settings(
                candidate,
                job,
                settings,
                scoring_weights=scoring_weights,
            )
        )
    ranked = _rank_candidates(applications)
    _write_job_candidate_cache(job.id, ranked)
    return ranked


def get_job(job_id: str) -> BambooHRJob:
    for job in DEMO_JOBS:
        if job.id == job_id:
            return job
    raise KeyError(job_id)


def score_job(job_id: str, scoring_weights: dict[str, int] | None = None):
    job = get_job(job_id)
    candidates = candidates_for_job(job_id, scoring_weights=scoring_weights)
    return {
        "scoreRun": ScoreRun(
            id=f"run-{uuid4().hex[:12]}",
            job_id=job.id,
            scored_candidate_count=len(candidates),
        ),
        "job": job,
        "candidates": candidates,
    }


async def score_job_for_settings(
    job_id: str,
    settings: Settings | None = None,
    *,
    scoring_weights: dict[str, int] | None = None,
):
    if settings and settings.outposthr_integration_mode == "bamboohr":
        job, candidates = await candidates_for_job_for_settings(
            job_id,
            settings,
            force_refresh=True,
            scoring_weights=scoring_weights,
        )
        return {
            "scoreRun": ScoreRun(
                id=f"run-{uuid4().hex[:12]}",
                job_id=job.id,
                scored_candidate_count=len(candidates),
                model="deterministic-bamboohr-mvp",
            ),
            "job": job,
            "candidates": candidates,
        }
    return score_job(job_id, scoring_weights=scoring_weights)


async def resume_file_for_application(
    application_id: str, settings: Settings | None = None
) -> tuple[bytes, str, str]:
    content, content_type, filename = await original_resume_file_for_application(
        application_id, settings
    )
    return _pdf_resume_preview(_numeric_application_id(application_id), content, content_type, filename)


async def original_resume_file_for_application(
    application_id: str, settings: Settings | None = None
) -> tuple[bytes, str, str]:
    numeric_id = _numeric_application_id(application_id)
    cached = _read_resume_cache(numeric_id)
    if cached:
        return cached

    if not settings or settings.outposthr_integration_mode != "bamboohr":
        raise KeyError(application_id)

    client = BambooHRClient(settings)
    detail = await client.get(f"/api/v1/applicant_tracking/applications/{numeric_id}")
    applicant = _applicant_from_bamboohr({}, detail)
    for reference in _resume_download_references(detail, applicant):
        content, content_type = await client.get_bytes(reference)
        if not content:
            continue
        filename = _resume_filename(reference, content_type)
        _write_resume_cache(numeric_id, content, content_type, filename)
        return content, content_type, filename
    raise KeyError(application_id)


async def resume_preview_pages_for_application(
    application_id: str, settings: Settings | None = None
) -> dict[str, Any]:
    content, _, filename = await resume_file_for_application(application_id, settings)
    pages = _render_pdf_preview_pages(_numeric_application_id(application_id), content)
    return {"pageCount": len(pages), "filename": filename}


async def resume_preview_page_for_application(
    application_id: str, page_number: int, settings: Settings | None = None
) -> tuple[bytes, str]:
    if page_number < 1:
        raise KeyError(application_id)
    content, _, _ = await resume_file_for_application(application_id, settings)
    pages = _render_pdf_preview_pages(_numeric_application_id(application_id), content)
    if page_number > len(pages):
        raise KeyError(application_id)
    return pages[page_number - 1].read_bytes(), "image/png"


def score_candidate(
    candidate: CandidateApplication,
    job: BambooHRJob,
    *,
    scoring_weights: dict[str, int] | None = None,
) -> CandidateApplication:
    scoring_text = _candidate_scoring_text(candidate)
    resume = scoring_text.casefold()
    has_comparison_text = bool(scoring_text.strip())
    matched: list[str] = []
    matched_requirements: list[tuple[JobRequirement, str]] = []
    missing: list[str] = []
    requirement_assessments: list[RequirementAssessment] = []
    required_hits = 0
    preferred_hits = 0
    evidence_label = _comparison_evidence_label(candidate)

    for requirement in job.requirements:
        match_strength = _requirement_match_strength(requirement, scoring_text)
        hit = match_strength >= 1
        partial = match_strength > 0 and not hit
        if hit:
            excerpt = _evidence_excerpt(scoring_text, _meaningful_keywords(requirement.keywords))
            if requirement.importance == "required":
                required_hits += 1
            else:
                preferred_hits += 1
            matched_requirements.append((requirement, excerpt))
            matched.append(requirement.label)
            requirement_assessments.append(
                RequirementAssessment(
                    name=requirement.label,
                    normalized_name=_normalized_requirement_name(requirement.label),
                    category=_requirement_category(requirement.label),
                    importance=requirement.importance,
                    status="matched",
                    source_text=requirement.label,
                    evidence=[excerpt] if excerpt else [],
                    rationale=f"{evidence_label.capitalize()} includes direct evidence for this requirement.",
                )
            )
        elif partial:
            excerpt = _evidence_excerpt(scoring_text, _meaningful_keywords(requirement.keywords))
            missing.append(requirement.label)
            requirement_assessments.append(
                RequirementAssessment(
                    name=requirement.label,
                    normalized_name=_normalized_requirement_name(requirement.label),
                    category=_requirement_category(requirement.label),
                    importance=requirement.importance,
                    status="partial",
                    source_text=requirement.label,
                    evidence=[excerpt] if excerpt else [],
                    rationale="Related evidence appears in the resume, but it does not clearly prove this requirement.",
                )
            )
        else:
            missing.append(requirement.label)
            requirement_assessments.append(
                RequirementAssessment(
                    name=requirement.label,
                    normalized_name=_normalized_requirement_name(requirement.label),
                    category=_requirement_category(requirement.label),
                    importance=requirement.importance,
                    status="missing",
                    source_text=requirement.label,
                    evidence=[],
                    rationale="No clear resume evidence was found for this requirement.",
                )
            )

    required_total = sum(1 for item in job.requirements if item.importance == "required")
    preferred_total = sum(1 for item in job.requirements if item.importance == "preferred")
    required_score = required_hits / max(1, required_total)
    preferred_score = preferred_hits / preferred_total if preferred_total else 0
    if required_total and preferred_total:
        skills_score = round((required_score * 0.85 + preferred_score * 0.15) * 100)
    elif required_total:
        skills_score = round(required_score * 100)
    else:
        skills_score = round(preferred_score * 100)
    experience_score = _experience_score(scoring_text, job.description)
    role_score = _role_alignment_score(job, scoring_text, requirement_assessments)
    education_score = _education_score(scoring_text, job.description)
    if scoring_weights:
        overall = _weighted_candidate_score(
            candidate,
            required_score=round(required_score * 100),
            preferred_score=round(preferred_score * 100),
            experience_score=experience_score,
            role_score=role_score,
            scoring_weights=scoring_weights,
        )
    else:
        overall = round(
            skills_score * 0.45
            + experience_score * 0.30
            + role_score * 0.20
            + education_score * 0.05
        )
    if candidate.resume_parse_status in {"missing", "failed"}:
        overall = min(overall, 42)
    elif candidate.resume_parse_status == "partial" and candidate.resume_text_length < 80:
        overall = min(overall, 65)
    if not has_comparison_text:
        overall = min(overall, 20)

    analysis = CandidateAnalysis(
        overall_score=overall,
        band=_band(overall),
        confidence=_analysis_confidence(candidate),
        dimension_scores=[
            DimensionScore(name="Skills", score=skills_score, rationale=f"{required_hits} of {required_total or 0} required requirements and {preferred_hits} of {preferred_total or 0} preferred requirements matched."),
            DimensionScore(name="Experience", score=experience_score, rationale="Estimated from resume seniority, duration clues, responsibilities, and outcomes."),
            DimensionScore(name="Role", score=role_score, rationale="Measures how closely the resume evidence aligns with this job's core responsibilities."),
            DimensionScore(name="Education", score=education_score, rationale="Education is only penalized when the job explicitly asks for a degree or certification."),
        ],
        requirement_assessments=requirement_assessments,
        matched_resume_evidence=matched[:6],
        missing_job_requirements=missing,
        risks_or_concerns=_risks(candidate, missing),
        limitations=_analysis_limitations(candidate),
        signal_summary=_fit_summary(candidate, overall, requirement_assessments),
        suggested_next_action=_next_action(overall, requirement_assessments),
        interview_questions=_questions(job, candidate, missing, matched_requirements),
    )
    return candidate.model_copy(update={"analysis": analysis})


async def score_candidate_for_settings(
    candidate: CandidateApplication,
    job: BambooHRJob,
    settings: Settings,
    *,
    scoring_weights: dict[str, int] | None = None,
) -> CandidateApplication:
    if not settings.gemini_api_key or candidate.resume_parse_status != "parsed":
        return score_candidate(candidate, job, scoring_weights=scoring_weights)
    try:
        assessment = await assess_fit(
            _fit_job_snapshot(job),
            _fit_resume_snapshot(candidate),
        )
    except (FitScoringConfigurationError, ValueError) as exc:
        print(f"outposthr_fit_scoring_fallback type={exc.__class__.__name__} detail={str(exc)[:300]}")
        return score_candidate(candidate, job, scoring_weights=scoring_weights)
    except Exception as exc:
        print(f"outposthr_fit_scoring_fallback type={exc.__class__.__name__} detail={str(exc)[:300]}")
        return score_candidate(candidate, job, scoring_weights=scoring_weights)
    scored = _candidate_from_fit_assessment(candidate, job, assessment)
    if scoring_weights:
        return _candidate_with_weighted_fit_score(scored, scoring_weights)
    return scored


def _candidate_with_weighted_fit_score(
    candidate: CandidateApplication,
    scoring_weights: dict[str, int],
) -> CandidateApplication:
    analysis = candidate.analysis
    if not analysis:
        return candidate
    requirements = analysis.requirement_assessments
    required = [item for item in requirements if item.importance == "required"]
    preferred = [item for item in requirements if item.importance == "preferred"]
    skills_score = _dimension_score(analysis.dimension_scores, "Skills")
    required_score = _matched_requirement_score(required, default=skills_score)
    preferred_score = _matched_requirement_score(preferred, default=0)
    overall = _weighted_candidate_score(
        candidate,
        required_score=required_score,
        preferred_score=preferred_score,
        experience_score=_dimension_score(analysis.dimension_scores, "Experience"),
        role_score=_dimension_score(analysis.dimension_scores, "Role"),
        scoring_weights=scoring_weights,
    )
    next_analysis = analysis.model_copy(
        update={
            "overall_score": overall,
            "band": _band(overall),
            "signal_summary": _fit_summary(candidate, overall, requirements),
            "suggested_next_action": _next_action(overall, requirements),
        }
    )
    return candidate.model_copy(update={"analysis": next_analysis})


def _dimension_score(dimensions: list[DimensionScore], name: str) -> int:
    for dimension in dimensions:
        if dimension.name.casefold() == name.casefold():
            return dimension.score
    return 50


def _matched_requirement_score(
    requirements: list[RequirementAssessment],
    *,
    default: int,
) -> int:
    if not requirements:
        return default
    matched = sum(1 for item in requirements if item.status == "matched")
    return round((matched / len(requirements)) * 100)


def _weighted_candidate_score(
    candidate: CandidateApplication,
    *,
    required_score: int,
    preferred_score: int,
    experience_score: int,
    role_score: int,
    scoring_weights: dict[str, int],
) -> int:
    weights = _normalized_scoring_weights(scoring_weights)
    resume_score = round((experience_score + role_score) / 2)
    rating_score = round((candidate.rating or 0) * 20) if candidate.rating else 50
    signals_score = _signal_score(candidate)
    components = {
        "resume": resume_score,
        "required": required_score,
        "preferred": preferred_score,
        "rating": rating_score,
        "signals": signals_score,
    }
    total = sum(weights.values()) or 1
    return round(
        sum(components[key] * weight for key, weight in weights.items()) / total
    )


def _normalized_scoring_weights(scoring_weights: dict[str, int]) -> dict[str, int]:
    defaults = {
        "resume": 35,
        "required": 30,
        "preferred": 15,
        "rating": 10,
        "signals": 10,
    }
    normalized: dict[str, int] = {}
    for key, default in defaults.items():
        try:
            normalized[key] = max(0, min(100, int(scoring_weights.get(key, default))))
        except (TypeError, ValueError):
            normalized[key] = default
    if not sum(normalized.values()):
        return defaults
    return normalized


def _rank_candidates(candidates: list[CandidateApplication]) -> list[CandidateApplication]:
    return sorted(
        candidates,
        key=lambda candidate: (
            candidate.analysis.overall_score if candidate.analysis else 0,
            candidate.applied_at,
        ),
        reverse=True,
    )


def _fit_job_snapshot(job: BambooHRJob) -> dict[str, Any]:
    return {
        "title": _clip_text(job.title, 300),
        "company": "BambooHR",
        "description": _clip_text(job.description, 24_000),
        "requirements": [
            {
                "label": requirement.label,
                "importance": requirement.importance,
                "sourceText": requirement.label,
            }
            for requirement in job.requirements[:40]
        ],
    }


def _fit_resume_snapshot(candidate: CandidateApplication) -> dict[str, Any]:
    parsed = candidate.resume_parsed_draft
    if isinstance(parsed, dict):
        try:
            draft = ProfileDraft.model_validate(parsed)
        except Exception:
            draft = None
        if draft:
            return _profile_draft_snapshot(draft)
    return {
        "headline": "",
        "summary": _clip_text(_redact_candidate_header(candidate.resume_text, candidate), 2_500),
        "skills": [],
        "experience": [],
        "projects": [],
        "education": [],
        "additionalSections": [],
    }


def _profile_draft_snapshot(draft: ProfileDraft) -> dict[str, Any]:
    return {
        "headline": "",
        "summary": "",
        "skills": [_clip_text(skill, 200) for skill in draft.skills[:100]],
        "experience": [
            {
                "title": _clip_text(item.title, 300),
                "company": _clip_text(item.company, 300),
                "dates": _clip_text(
                    " - ".join(value for value in (item.start_date, item.end_date) if value),
                    200,
                ),
                "highlights": [_clip_text(value, 500) for value in item.highlights[:10]],
            }
            for item in draft.work_experience[:20]
        ],
        "projects": [
            {
                "name": _clip_text(item.name, 300),
                "role": _clip_text(item.role, 300),
                "description": _clip_text(item.description, 1_500),
                "technologies": [_clip_text(value, 200) for value in item.technologies[:40]],
            }
            for item in draft.projects[:15]
        ],
        "education": [
            {
                "institution": _clip_text(item.institution, 300),
                "degree": _clip_text(item.degree, 300),
                "fieldOfStudy": _clip_text(item.field_of_study, 300),
                "description": _clip_text(item.description, 750),
            }
            for item in draft.education[:10]
        ],
        "additionalSections": [
            {
                "title": _clip_text(section.title, 300),
                "items": [_clip_text(item, 500) for item in section.items[:20]],
            }
            for section in draft.additional_sections[:10]
        ],
    }


def _candidate_from_fit_assessment(
    candidate: CandidateApplication,
    job: BambooHRJob,
    assessment: FitAssessment,
) -> CandidateApplication:
    requirement_assessments = [
        _outposthr_requirement_assessment(item, candidate)
        for item in assessment.requirement_assessments
    ]
    matched = [
        item.name
        for item in requirement_assessments
        if item.status == "matched"
    ]
    missing = [
        item.name
        for item in requirement_assessments
        if item.status in {"missing", "partial"}
    ]
    overall = round(final_score(assessment))
    analysis = CandidateAnalysis(
        overall_score=overall,
        band=_band(overall),
        confidence=_analysis_confidence(candidate),
        dimension_scores=[
            DimensionScore(name="Skills", score=assessment.skills_score, rationale="Scored by the original Outpost fit scorer against requirement-level evidence."),
            DimensionScore(name="Experience", score=assessment.experience_score, rationale="Scored from demonstrated responsibilities, outcomes, duration clues, and relevant projects."),
            DimensionScore(name="Role", score=assessment.role_alignment_score, rationale="Scored from the candidate's demonstrated work versus this job's core responsibilities."),
            DimensionScore(name="Education", score=assessment.education_score, rationale="Only evaluated when the BambooHR job mentions education or certification."),
        ],
        requirement_assessments=requirement_assessments,
        matched_resume_evidence=matched[:6],
        missing_job_requirements=missing,
        risks_or_concerns=_risks(candidate, missing),
        limitations=_analysis_limitations(candidate),
        signal_summary=_fit_summary(candidate, overall, requirement_assessments),
        suggested_next_action=_next_action(overall, requirement_assessments),
        interview_questions=_questions(
            job,
            candidate,
            missing,
            [
                (
                    JobRequirement(
                        label=item.name,
                        importance=item.importance,
                        keywords=[item.normalized_name],
                    ),
                    item.evidence[0] if item.evidence else "",
                )
                for item in requirement_assessments
                if item.status == "matched"
            ],
        ),
    )
    return candidate.model_copy(update={"analysis": analysis})


def _outposthr_requirement_assessment(
    item: Any,
    candidate: CandidateApplication,
) -> RequirementAssessment:
    evidence = [
        cleaned
        for cleaned in (_clean_fit_evidence(value, candidate) for value in item.evidence)
        if cleaned
    ]
    status = item.status
    rationale = item.rationale
    if status == "matched" and not evidence:
        status = "partial"
        rationale = "Related resume context exists, but no concrete evidence survived validation for this requirement."
    return RequirementAssessment(
        name=_compact_requirement_name(item.name),
        normalized_name=item.normalized_name,
        category=item.category,
        importance=item.importance,
        status=status,
        source_text=item.source_text,
        evidence=evidence,
        rationale=rationale,
    )


def _compact_requirement_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name).strip(" .")
    cleaned = re.sub(r"^proficient\s+with\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^experience\s+with\s+", "", cleaned, flags=re.IGNORECASE)
    if len(cleaned) <= 70:
        return cleaned
    separators = r"\s+(?:and|or|with|including)\s+|[,;/]"
    pieces = [piece.strip(" .") for piece in re.split(separators, cleaned) if piece.strip(" .")]
    if pieces and len(pieces[0]) >= 4:
        return _clip_text(pieces[0], 70)
    return _clip_text(cleaned, 70)


def _redact_candidate_header(text: str, candidate: CandidateApplication) -> str:
    redacted = text
    for value in (candidate.candidate_name, candidate.email, candidate.phone, candidate.location):
        if value:
            redacted = re.sub(re.escape(value), " ", redacted, flags=re.IGNORECASE)
    redacted = re.sub(r"\S+@\S+", " ", redacted)
    redacted = re.sub(r"https?://\S+|www\.\S+", " ", redacted, flags=re.IGNORECASE)
    redacted = re.sub(r"\+?\d[\d\s().-]{7,}\d", " ", redacted)
    return _strip_markup(redacted)


def _clean_fit_evidence(value: str, candidate: CandidateApplication) -> str:
    cleaned = _redact_candidate_header(value, candidate)
    cleaned = re.sub(
        r"^(summary|experience|skills|project|education|additional sections?)\s*:\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    generic_patterns = (
        "highly skilled",
        "professional with years of experience",
        "years of experience in developing",
    )
    if any(pattern in cleaned.casefold() for pattern in generic_patterns):
        return ""
    return _clip_text(cleaned, 120)


def _profile_draft_scoring_text(draft: ProfileDraft) -> str:
    parts: list[str] = []
    if draft.summary:
        parts.append(f"Summary: {draft.summary}")
    for item in draft.work_experience:
        heading = " ".join(
            value
            for value in (item.title, item.company, item.start_date, item.end_date)
            if value
        )
        if heading:
            parts.append(f"Experience: {heading}")
        parts.extend(item.highlights)
    for item in draft.projects:
        project = " ".join(
            value
            for value in (item.name, item.role, item.description, " ".join(item.technologies))
            if value
        )
        if project:
            parts.append(f"Project: {project}")
    for item in draft.education:
        education = " ".join(
            value
            for value in (
                item.institution,
                item.degree,
                item.field_of_study,
                item.start_date,
                item.end_date,
                item.description,
            )
            if value
        )
        if education:
            parts.append(f"Education: {education}")
    if draft.skills:
        parts.append(f"Skills: {', '.join(draft.skills)}")
    for section in draft.additional_sections:
        if section.items:
            parts.append(f"{section.title}: {'; '.join(section.items)}")
    return _strip_markup(" ".join(parts))


def _candidate_scoring_text(candidate: CandidateApplication) -> str:
    parsed = candidate.resume_parsed_draft
    if isinstance(parsed, dict):
        try:
            structured = _profile_draft_scoring_text(ProfileDraft.model_validate(parsed))
        except Exception:
            structured = ""
        if structured:
            return structured
    return _redact_candidate_header(candidate.resume_text, candidate)


async def _agent_parsed_comparison_text(
    comparison_text: CandidateComparisonText,
) -> CandidateComparisonText:
    if comparison_text.status != "parsed" or not comparison_text.text.strip():
        return comparison_text
    try:
        draft = await parse_resume_with_agent(comparison_text.text)
    except Exception as exc:
        return CandidateComparisonText(
            text=comparison_text.text,
            source=comparison_text.source,
            status=comparison_text.status,
            note=(
                f"{comparison_text.note} Agent parser unavailable; "
                f"using extracted resume text for scoring ({exc.__class__.__name__})."
            )[:500],
            raw_text=comparison_text.raw_text or comparison_text.text,
            parsed_draft=comparison_text.parsed_draft,
        )
    structured_text = _profile_draft_scoring_text(draft)
    if not structured_text:
        return comparison_text
    return CandidateComparisonText(
        text=structured_text,
        source=comparison_text.source,
        status=comparison_text.status,
        note=(
            "Resume attachment was parsed by the profile agent and converted into "
            "structured scoring text."
        ),
        raw_text=comparison_text.raw_text or comparison_text.text,
        parsed_draft=draft.model_dump(mode="json", by_alias=True),
    )


def draft_writeback(request: DraftWritebackRequest) -> DraftWritebackRecord:
    record = DraftWritebackRecord(id=f"draft-{uuid4().hex[:12]}", **request.model_dump())
    WRITEBACKS.insert(0, record)
    return record


def _read_candidate_cache() -> list[CandidateApplication]:
    if not CANDIDATE_CACHE_FILE.exists():
        return []
    try:
        metadata = json.loads(CANDIDATE_CACHE_META_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if metadata.get("scoringVersion") != OUTPOSTHR_SCORING_VERSION:
        return []
    try:
        payload = json.loads(CANDIDATE_CACHE_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    candidates: list[CandidateApplication] = []
    for item in payload:
        try:
            candidates.append(CandidateApplication.model_validate(item))
        except Exception:
            continue
    return candidates


def _write_job_candidate_cache(
    job_id: str, candidates: list[CandidateApplication]
) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    existing = [candidate for candidate in _read_candidate_cache() if candidate.job_id != job_id]
    merged = [*existing, *candidates]
    CANDIDATE_CACHE_FILE.write_text(
        json.dumps([candidate.model_dump(mode="json") for candidate in merged], indent=2)
    )
    CANDIDATE_CACHE_META_FILE.write_text(
        json.dumps({"scoringVersion": OUTPOSTHR_SCORING_VERSION}, indent=2)
    )


def _numeric_application_id(application_id: str) -> int:
    if application_id.isdigit():
        return int(application_id)
    match = re.search(r"(\d+)$", application_id)
    if not match:
        raise KeyError(application_id)
    return int(match.group(1))


def _resume_cache_paths(application_id: int) -> tuple[Path, Path]:
    return (
        RESUME_CACHE_DIR / f"{application_id}.bin",
        RESUME_CACHE_DIR / f"{application_id}.json",
    )


def _resume_preview_cache_paths(application_id: int) -> tuple[Path, Path]:
    return (
        RESUME_CACHE_DIR / f"{application_id}.preview.pdf",
        RESUME_CACHE_DIR / f"{application_id}.preview.json",
    )


def _resume_page_cache_dir(application_id: int) -> Path:
    return RESUME_CACHE_DIR / f"{application_id}.pages"


def _read_resume_cache(application_id: int) -> tuple[bytes, str, str] | None:
    file_path, meta_path = _resume_cache_paths(application_id)
    if not file_path.exists() or not meta_path.exists():
        return None
    try:
        metadata = json.loads(meta_path.read_text())
        return (
            file_path.read_bytes(),
            str(metadata.get("contentType") or "application/octet-stream"),
            str(metadata.get("filename") or "resume.pdf"),
        )
    except (OSError, json.JSONDecodeError):
        return None


def _write_resume_cache(
    application_id: int, content: bytes, content_type: str, filename: str
) -> None:
    RESUME_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    file_path, meta_path = _resume_cache_paths(application_id)
    file_path.write_bytes(content)
    meta_path.write_text(
        json.dumps(
            {
                "contentType": content_type or "application/octet-stream",
                "filename": filename,
                "cachedAt": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )


def _pdf_resume_preview(
    application_id: int, content: bytes, content_type: str, filename: str
) -> tuple[bytes, str, str]:
    normalized_type = content_type.partition(";")[0].strip().casefold()
    if normalized_type == "application/pdf" or content.startswith(b"%PDF"):
        return content, content_type or "application/pdf", filename

    preview_path, meta_path = _resume_preview_cache_paths(application_id)
    if preview_path.exists() and meta_path.exists():
        try:
            metadata = json.loads(meta_path.read_text())
            preview_engine = metadata.get("previewEngine")
            stale_text_preview = (
                preview_engine == "text"
                and _is_office_document(content, content_type, filename)
                and _find_office_converter()
            )
            if preview_engine in {"libreoffice", "text"} and not stale_text_preview:
                return (
                    preview_path.read_bytes(),
                    "application/pdf",
                    str(metadata.get("filename") or "resume-preview.pdf"),
                )
        except (OSError, json.JSONDecodeError):
            pass

    converted = _office_document_to_pdf_preview(content, content_type, filename)
    if converted:
        preview_pdf, preview_engine = converted
    else:
        text = _resume_text_from_bytes(content, content_type)
        if not text:
            text = (
                "OutpostHR downloaded this BambooHR resume attachment, but the file "
                "type could not be converted into readable preview text."
            )

        preview_pdf = _text_to_pdf_preview(text, filename)
        preview_engine = "text"
    preview_filename = f"{Path(filename).stem or 'resume'}-preview.pdf"
    RESUME_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    preview_path.write_bytes(preview_pdf)
    meta_path.write_text(
        json.dumps(
            {
                "filename": preview_filename,
                "sourceFilename": filename,
                "previewEngine": preview_engine,
                "cachedAt": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )
    return preview_pdf, "application/pdf", preview_filename


def _office_document_to_pdf_preview(
    content: bytes, content_type: str, filename: str
) -> tuple[bytes, str] | None:
    if not _is_office_document(content, content_type, filename):
        return None
    converter = _find_office_converter()
    if not converter:
        return None

    suffix = Path(filename).suffix.lower()
    if suffix not in {".doc", ".docx", ".odt", ".rtf"}:
        suffix = ".docx" if content.startswith(b"PK") else suffix
    if suffix not in {".doc", ".docx", ".odt", ".rtf"}:
        return None

    try:
        with TemporaryDirectory(prefix="outposthr-resume-office-") as directory:
            root = Path(directory)
            profile = root / "lo-profile"
            runtime = root / "lo-runtime"
            runtime.mkdir()
            source_path = root / f"resume{suffix}"
            source_path.write_bytes(content)
            completed = subprocess.run(
                [
                    converter,
                    "--headless",
                    "--nologo",
                    "--nofirststartwizard",
                    "--nodefault",
                    "--nolockcheck",
                    f"-env:UserInstallation=file:///{profile.as_posix()}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(root),
                    str(source_path),
                ],
                check=False,
                capture_output=True,
                env={
                    **dict(os.environ),
                    "HOME": str(profile),
                    "XDG_CONFIG_HOME": str(profile / "config"),
                    "XDG_CACHE_HOME": str(profile / "cache"),
                    "XDG_RUNTIME_DIR": str(runtime),
                    "SAL_USE_VCLPLUGIN": "svp",
                },
                timeout=120,
            )
            output_path = source_path.with_suffix(".pdf")
            if completed.returncode != 0 or not output_path.exists():
                return None
            pdf = output_path.read_bytes()
            if pdf.startswith(b"%PDF"):
                return pdf, "libreoffice"
    except Exception:
        return None
    return None


def _is_office_document(content: bytes, content_type: str, filename: str) -> bool:
    suffix = Path(filename).suffix.lower()
    normalized_type = content_type.partition(";")[0].strip().casefold()
    return (
        suffix in {".doc", ".docx", ".odt", ".rtf"}
        or normalized_type
        in {
            "application/msword",
            "application/rtf",
            "application/vnd.oasis.opendocument.text",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        or content.startswith(b"PK")
    )


def _find_office_converter() -> str | None:
    for executable in ("libreoffice", "soffice", "lowriter"):
        converter = shutil.which(executable)
        if converter:
            return converter

    candidates = [
        Path(__file__).resolve().parents[2] / ".tools" / "libreoffice" / "program" / "soffice.exe",
        Path(__file__).resolve().parents[2] / ".tools" / "LibreOffice" / "program" / "soffice.exe",
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files\OpenOffice 4\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\OpenOffice 4\program\soffice.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _render_pdf_preview_pages(application_id: int, pdf: bytes) -> list[Path]:
    if not pdf.startswith(b"%PDF"):
        raise RuntimeError("Resume preview is not a PDF.")

    digest = hashlib.sha256(pdf).hexdigest()
    page_dir = _resume_page_cache_dir(application_id)
    meta_path = page_dir / "pages.json"

    try:
        metadata = json.loads(meta_path.read_text())
        page_count = int(metadata.get("pageCount") or 0)
        cached_pages = [page_dir / f"page-{index}.png" for index in range(1, page_count + 1)]
        if metadata.get("sha256") == digest and cached_pages and all(path.exists() for path in cached_pages):
            return cached_pages
    except (OSError, ValueError, json.JSONDecodeError):
        pass

    try:
        page_count = len(PdfReader(BytesIO(pdf)).pages)
    except Exception as exc:
        raise RuntimeError("Could not inspect resume PDF pages.") from exc
    if page_count < 1:
        raise RuntimeError("Resume PDF has no pages.")
    if page_count > 20:
        raise RuntimeError("Resume PDF has too many pages to preview.")

    page_dir.mkdir(parents=True, exist_ok=True)
    for old_page in page_dir.glob("page-*.png"):
        old_page.unlink(missing_ok=True)

    with TemporaryDirectory(prefix="outposthr-resume-pages-") as directory:
        root = Path(directory)
        rendered_pages = render_pdf_pages_to_png(pdf, root, dpi=160, max_pages=20)
        if len(rendered_pages) != page_count:
            raise RuntimeError("Resume PDF page render was incomplete.")
        cached_pages: list[Path] = []
        for index, source in enumerate(rendered_pages, start=1):
            target = page_dir / f"page-{index}.png"
            target.write_bytes(source.read_bytes())
            cached_pages.append(target)

    meta_path.write_text(
        json.dumps(
            {
                "sha256": digest,
                "pageCount": page_count,
                "cachedAt": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )
    return cached_pages


def _text_to_pdf_preview(text: str, source_filename: str) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=0.62 * inch,
        rightMargin=0.62 * inch,
        topMargin=0.58 * inch,
        bottomMargin=0.58 * inch,
        title="OutpostHR resume preview",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "OutpostHRTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        spaceAfter=8,
    )
    body_style = ParagraphStyle(
        "OutpostHRBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8.8,
        leading=12.5,
        spaceAfter=5,
    )
    story = [
        Paragraph(f"Resume preview: {html.escape(source_filename)}", title_style),
        Spacer(1, 5),
    ]
    paragraphs = [chunk.strip() for chunk in re.split(r"\n{2,}", text.strip()) if chunk.strip()]
    if not paragraphs:
        paragraphs = [text.strip()]
    for chunk in paragraphs[:80]:
        story.append(Paragraph(html.escape(chunk).replace("\n", "<br/>"), body_style))
    document.build(story)
    pdf = buffer.getvalue()
    if not pdf.startswith(b"%PDF"):
        raise RuntimeError("Could not generate resume PDF preview.")
    return pdf


def _resume_filename(reference: str, content_type: str) -> str:
    name = reference.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    if name and "." in name:
        return name
    normalized_type = content_type.partition(";")[0].strip().casefold()
    if normalized_type == "application/pdf":
        return "resume.pdf"
    if normalized_type == "text/plain":
        return "resume.txt"
    if normalized_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        return "resume.docx"
    return "resume"


def _comparison_evidence_label(candidate: CandidateApplication) -> str:
    if candidate.resume_text_source == "demo_resume":
        return "demo resume"
    if candidate.resume_text_source == "bamboohr_attachment":
        return "parsed resume"
    if candidate.resume_text_source == "bamboohr_application":
        return "BambooHR application text"
    return "available profile text"


def _analysis_confidence(candidate: CandidateApplication):
    if candidate.resume_parse_status == "parsed":
        return "high"
    if candidate.resume_parse_status == "partial" and candidate.resume_text_length >= 80:
        return "medium"
    return "low"


def _analysis_limitations(candidate: CandidateApplication) -> list[str]:
    if candidate.resume_parse_status == "parsed":
        return []
    if candidate.resume_parse_status == "partial":
        return [
            "No parsed resume attachment text is available yet; this score uses BambooHR application/profile text."
        ]
    if candidate.resume_parse_status == "failed":
        return [candidate.resume_parse_note or "Resume parsing failed for this application."]
    return [
        candidate.resume_parse_note
        or "No resume or application text was available, so scoring is based only on BambooHR status, notes, and rating."
    ]


def _signal_score(candidate: CandidateApplication) -> int:
    score = 70
    for signal in candidate.signals:
        if signal.sentiment == "positive":
            score += 10
        elif signal.sentiment == "concern":
            score -= 14
    return max(0, min(100, score))


def _soft_keyword_match(keyword: str, resume: str) -> bool:
    tokens = [token for token in re.split(r"[^a-z0-9+#.]+", keyword.casefold()) if len(token) >= 4]
    return bool(tokens) and any(token in resume for token in tokens)


def _requirement_match_strength(requirement: JobRequirement, resume_text: str) -> float:
    resume = resume_text.casefold()
    if not resume.strip():
        return 0
    keywords = _core_requirement_keywords(requirement)
    if not keywords:
        return 0
    phrase_hits = [
        keyword
        for keyword in keywords
        if " " in keyword and keyword.casefold() in resume
    ]
    token_hits = [
        keyword
        for keyword in keywords
        if " " not in keyword and re.search(rf"\b{re.escape(keyword.casefold())}\b", resume)
    ]
    required_hits = max(1, min(len(keywords), 3))
    if len(keywords) >= 4:
        required_hits = max(3, round(len(keywords) * 0.65))
    if phrase_hits:
        return 1
    if len(token_hits) >= required_hits:
        return 1
    if len(token_hits) == 1:
        return 0.5
    if len(token_hits) >= 2:
        return 0.5
    return 0


def _core_requirement_keywords(requirement: JobRequirement) -> list[str]:
    keywords = _meaningful_keywords(requirement.keywords)
    generic = {
        "b2b",
        "brand",
        "budget",
        "campaign",
        "campaigns",
        "department",
        "marketing",
        "market",
        "product",
        "professional",
        "proficient",
        "sales",
        "share",
        "team",
        "teams",
        "years",
    }
    core = [
        keyword
        for keyword in keywords
        if " " in keyword or keyword.casefold() not in generic
    ]
    return core or keywords


def _meaningful_keywords(keywords: list[str]) -> list[str]:
    ignored = {
        "our",
        "ideal",
        "will",
        "with",
        "and",
        "the",
        "for",
        "you",
        "your",
        "this",
        "that",
        "from",
        "into",
        "experience",
        "manager",
        "manage",
        "develop",
        "increase",
        "evaluate",
        "optimize",
        "analyze",
        "oversee",
        "proficient",
        "understand",
        "preparing",
    }
    result: list[str] = []
    for keyword in keywords:
        normalized = keyword.strip(" .,:;()[]")
        if not normalized:
            continue
        if " " not in normalized and normalized.casefold() in ignored:
            continue
        if normalized.casefold() not in [item.casefold() for item in result]:
            result.append(normalized)
    return result


def _normalized_requirement_name(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#.]+", " ", label.casefold())).strip()


def _requirement_category(label: str):
    lowered = label.casefold()
    if any(token in lowered for token in ("degree", "certification", "certified", "bachelor", "master")):
        return "education_or_certification"
    if any(token in lowered for token in ("years", "senior", "manager", "lead")):
        return "seniority"
    if any(token in lowered for token in ("communication", "collaboration", "stakeholder", "leadership")):
        return "soft_skill"
    if any(token in lowered for token in ("software", "python", "java", "sql", "aws", "crm", "analytics", "seo", "campaign")):
        return "technical_skill"
    return "responsibility"


def _experience_score(resume_text: str, job_text: str) -> int:
    resume = resume_text.casefold()
    if not resume.strip():
        return 0
    years = [int(value) for value in re.findall(r"(\d+)\+?\s+years?", resume)]
    if years:
        max_years = max(years)
        if max_years >= 8:
            return 92
        if max_years >= 5:
            return 78
        if max_years >= 3:
            return 66
    if any(token in resume for token in ("lead", "manager", "senior", "owned", "managed", "strategy")):
        return 72
    if len(resume_text.strip()) >= 800:
        return 64
    return 52


def _role_alignment_score(
    job: BambooHRJob,
    resume_text: str,
    assessments: list[RequirementAssessment],
) -> int:
    if not assessments:
        return 55
    weighted = 0
    total = 0
    for assessment in assessments:
        weight = 2 if assessment.importance == "required" else 1
        total += weight
        if assessment.status == "matched":
            weighted += 100 * weight
        elif assessment.status == "partial":
            weighted += 58 * weight
    score = round(weighted / max(1, total))
    title_tokens = [
        token
        for token in re.split(r"[^a-z0-9+#.]+", job.title.casefold())
        if len(token) >= 4
    ]
    if title_tokens and any(token in resume_text.casefold() for token in title_tokens):
        score = min(100, score + 8)
    return score


def _education_score(resume_text: str, job_text: str) -> int:
    if not resume_text.strip():
        return 0
    job = job_text.casefold()
    if not any(token in job for token in ("degree", "bachelor", "master", "mba", "certification", "certified")):
        return 100
    resume = resume_text.casefold()
    if any(token in resume for token in ("degree", "bachelor", "master", "mba", "certification", "certified", "university")):
        return 86
    return 48


def _band(score: int):
    if score >= 85:
        return "strong"
    if score >= 72:
        return "qualified"
    if score >= 58:
        return "review"
    return "low"


def _risks(candidate: CandidateApplication, missing: list[str]) -> list[str]:
    risks = [signal.value for signal in candidate.signals if signal.sentiment == "concern"]
    if missing:
        risks.append(f"Missing or thin evidence for {missing[0].lower()}.")
    return risks or ["No major concern found in available BambooHR signals."]


def _fit_summary(
    candidate: CandidateApplication,
    score: int,
    assessments: list[RequirementAssessment],
) -> str:
    matched = [item for item in assessments if item.status == "matched"]
    missing = [item for item in assessments if item.status in {"missing", "partial"}]
    return (
        f"{candidate.candidate_name} scores {score} based on parsed resume evidence. "
        f"{len(matched)} requirements are clearly supported and {len(missing)} need confirmation."
    )


def _next_action(score: int, assessments: list[RequirementAssessment] | None = None) -> str:
    gaps = [item.name for item in assessments or [] if item.status in {"missing", "partial"}]
    if score >= 85:
        return "Advance to hiring manager review. Use the draft comment to record the strongest matched evidence before changing anything in BambooHR."
    if score >= 72:
        target = gaps[0].lower() if gaps else "the remaining unclear requirement"
        return f"Schedule a focused follow-up interview to confirm {target}."
    if score >= 58:
        target = gaps[0].lower() if gaps else "core job fit"
        return f"Keep in review and ask for direct evidence of {target} before moving forward."
    return "Do not advance until HR confirms stronger resume or screening evidence for the core requirements."


def _sentences(text: str) -> list[str]:
    normalized = _strip_markup(text)
    return [
        sentence.strip(" -\t")
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", normalized)
        if sentence.strip(" -\t")
    ]


def _clip_text(text: str | None, limit: int = 150) -> str:
    if text is None:
        return ""
    normalized = _strip_markup(text)
    if len(normalized) <= limit:
        return normalized
    clipped = normalized[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{clipped}..."


def _evidence_excerpt(text: str, keywords: list[str], *, fallback: str = "") -> str:
    lowered_keywords = [
        keyword.casefold()
        for keyword in sorted(keywords, key=lambda value: (len(value.split()), len(value)), reverse=True)
        if keyword.strip()
    ]
    for sentence in _sentences(text):
        sentence_lower = sentence.casefold()
        if any(keyword in sentence_lower for keyword in lowered_keywords):
            return _clip_text(sentence)
    return _clip_text(fallback)


def _questions(
    job: BambooHRJob,
    candidate: CandidateApplication,
    missing: list[str],
    matched_requirements: list[tuple[JobRequirement, str]],
) -> list[str]:
    questions: list[str] = []
    for requirement, excerpt in matched_requirements[:2]:
        if excerpt:
            questions.append(
                f"Can you walk through one recent example that proves {requirement.label.lower()}, including your ownership and measurable result?"
            )

    for item in missing[:3]:
        questions.append(
            f"What specific experience can you share that proves {item.lower()} for this {job.title} role?"
        )

    if candidate.resume_parse_status != "parsed":
        questions.append("Can you confirm which uploaded resume or application answer best represents the candidate's current experience?")

    if not questions:
        questions.append(
            f"Which recent project best proves readiness for {job.title}, and what outcome did it produce?"
        )

    deduped: list[str] = []
    for question in questions:
        if question not in deduped:
            deduped.append(question)
    return deduped[:4]


class BambooHRClient:
    def __init__(self, settings: Settings):
        if not settings.bamboohr_company_domain or not settings.bamboohr_api_key:
            raise RuntimeError(
                "BambooHR live mode requires BAMBOOHR_COMPANY_DOMAIN and BAMBOOHR_API_KEY in backend/.env"
            )
        company_domain = settings.bamboohr_company_domain.removeprefix("https://").removesuffix("/")
        self.base_url = (
            f"https://{company_domain}"
            if company_domain.endswith(".bamboohr.com")
            else f"https://{company_domain}.bamboohr.com"
        )
        self.api_key = settings.bamboohr_api_key

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            auth=(self.api_key, "x"),
            headers={"Accept": "application/json"},
            timeout=httpx.Timeout(12.0, connect=5.0),
            trust_env=False,
        ) as client:
            response = await client.get(path, params=params)
            response.raise_for_status()
            return response.json()

    async def get_bytes(self, path_or_url: str) -> tuple[bytes, str]:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            auth=(self.api_key, "x"),
            headers={"Accept": "application/pdf,text/plain,*/*"},
            timeout=httpx.Timeout(20.0, connect=5.0),
            trust_env=False,
        ) as client:
            response = await client.get(path_or_url)
            response.raise_for_status()
            return response.content, response.headers.get("content-type", "")

    async def public_job_detail(self, job_id: int) -> dict[str, Any]:
        if not job_id:
            return {}
        url = f"{self.base_url}/careers/{job_id}/detail"
        async with httpx.AsyncClient(
            headers={"Accept": "application/json"},
            timeout=httpx.Timeout(12.0, connect=5.0),
            trust_env=False,
        ) as client:
            try:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError):
                return {}
        result = payload.get("result") if isinstance(payload, dict) else {}
        job_opening = result.get("jobOpening") if isinstance(result, dict) else {}
        return job_opening if isinstance(job_opening, dict) else {}

    async def resume_text_from_application(
        self, detail: dict[str, Any], applicant: dict[str, Any]
    ) -> CandidateComparisonText:
        references = _resume_download_references(detail, applicant)
        if not references:
            return CandidateComparisonText(
                text="",
                source="fallback",
                status="missing",
                note="No resume attachment URL was present in the BambooHR application payload.",
            )

        errors: list[str] = []
        application_id = _numeric_application_id(str(detail.get("id") or "0"))
        for reference in references:
            try:
                content, content_type = await self.get_bytes(reference)
                if content:
                    _write_resume_cache(
                        application_id,
                        content,
                        content_type,
                        _resume_filename(reference, content_type),
                    )
                text = _resume_text_from_bytes(content, content_type)
            except Exception as exc:
                errors.append(exc.__class__.__name__)
                continue
            if text:
                return CandidateComparisonText(
                    text=text,
                    source="bamboohr_attachment",
                    status="parsed",
                    note="Fetched and parsed resume attachment text from BambooHR.",
                )

        error_note = ", ".join(errors[:3]) or "unsupported or empty resume content"
        return CandidateComparisonText(
            text="",
            source="bamboohr_attachment",
            status="failed",
            note=f"Found BambooHR resume attachment reference, but parsing failed: {error_note}.",
        )


def _ensure_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("jobs", "applications", "items", "data"):
            values = payload.get(key)
            if isinstance(values, list):
                return [item for item in values if isinstance(item, dict)]
    return []


def _label(value: Any, fallback: str = "") -> str:
    if isinstance(value, dict):
        return str(value.get("label") or fallback)
    if value is None:
        return fallback
    return str(value)


def _dt(value: Any) -> datetime:
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _strip_markup(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value)).strip()


def _html_to_text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    soup = BeautifulSoup(value, "html.parser")
    text = soup.get_text("\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _plain_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return _strip_markup(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return " ".join(filter(None, (_plain_text(item) for item in value)))
    if isinstance(value, dict):
        preferred = (
            value.get("text")
            or value.get("plainText")
            or value.get("parsedText")
            or value.get("value")
            or value.get("label")
            or value.get("name")
        )
        return _plain_text(preferred)
    return ""


def _first_text(*values: Any) -> str:
    for value in values:
        text = _plain_text(value)
        if text:
            return text
    return ""


def _compact_join(*values: Any) -> str:
    return " ".join(text for text in (_plain_text(value) for value in values) if text)


def _resume_download_references(*payloads: dict[str, Any]) -> list[str]:
    references: list[str] = []
    url_fields = {
        "url",
        "href",
        "downloadurl",
        "download_url",
        "fileurl",
        "file_url",
        "resumeurl",
        "resume_url",
        "resumedownloadurl",
        "resume_download_url",
    }

    def walk(value: Any, *, resume_context: bool = False) -> None:
        if isinstance(value, dict):
            object_label = " ".join(
                _plain_text(value.get(key))
                for key in ("name", "label", "title", "filename", "fileName")
            ).casefold()
            object_context = resume_context or any(
                token in object_label for token in ("resume", "cv")
            )
            for key, item in value.items():
                normalized_key = key.replace("-", "_").casefold()
                next_context = object_context or any(
                    token in normalized_key
                    for token in ("resume", "cv")
                )
                if isinstance(item, str) and (
                    normalized_key in url_fields or normalized_key.endswith("_url")
                ):
                    candidate = item.strip()
                    if next_context or _looks_like_resume_reference(candidate):
                        references.append(candidate)
                else:
                    walk(item, resume_context=next_context)
        elif isinstance(value, list):
            for item in value:
                walk(item, resume_context=resume_context)

    for payload in payloads:
        resume_file_id = payload.get("resumeFileId") or payload.get("resume_file_id")
        if resume_file_id:
            references.append(f"/api/v1/files/{resume_file_id}")
        walk(payload)

    deduped: list[str] = []
    for reference in references:
        if reference not in deduped:
            deduped.append(reference)
    return deduped


def _looks_like_resume_reference(value: str) -> bool:
    lowered = value.casefold()
    if "resume" in lowered or re.search(r"(?:^|[/_.-])cv(?:[/_.-]|$)", lowered):
        return True
    return any(lowered.endswith(extension) for extension in (".pdf", ".txt", ".doc", ".docx"))


def _resume_text_from_bytes(content: bytes, content_type: str = "") -> str:
    normalized_type = content_type.partition(";")[0].strip().casefold()
    if normalized_type == "application/pdf" or content.startswith(b"%PDF"):
        return extract_pdf_text_result(content).text.strip()
    if (
        normalized_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or content.startswith(b"PK")
    ):
        return _docx_text(content)
    if normalized_type in {"text/plain", "text/csv", "application/json"}:
        return content.decode("utf-8", errors="replace").strip()
    if normalized_type in {"text/html", "application/xhtml+xml"}:
        return ""
    try:
        decoded = content.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    if "\x00" in decoded:
        return ""
    return _strip_markup(decoded)


def _docx_text(content: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            document_xml = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile):
        return ""
    try:
        root = ElementTree.fromstring(document_xml)
    except ElementTree.ParseError:
        return ""
    paragraphs: list[str] = []
    for paragraph in root.iter():
        if not paragraph.tag.endswith("}p"):
            continue
        chunks = [
            node.text
            for node in paragraph.iter()
            if node.tag.endswith("}t") and node.text
        ]
        text = _strip_markup(" ".join(chunks))
        if text:
            paragraphs.append(text)
    if paragraphs:
        return "\n\n".join(paragraphs)

    chunks = [
        node.text
        for node in root.iter()
        if node.tag.endswith("}t") and node.text
    ]
    return _strip_markup(" ".join(chunks))


def _job_from_bamboohr(
    item: dict[str, Any], public_detail: dict[str, Any] | None = None
) -> BambooHRJob:
    public_detail = public_detail or {}
    job_id = int(item.get("id") or 0)
    title = _label(item.get("title"), _plain_text(public_detail.get("jobOpeningName")) or "Untitled BambooHR job")
    department = _label(item.get("department"), _plain_text(public_detail.get("departmentLabel")) or "Hiring")
    location = _label(item.get("location"), _plain_text(public_detail.get("location")) or "Remote or unspecified")
    status = _label(item.get("status"), _plain_text(public_detail.get("jobOpeningStatus")) or "Open")
    lead = item.get("hiringLead") if isinstance(item.get("hiringLead"), dict) else {}
    hiring_lead = " ".join(part for part in [lead.get("firstName"), lead.get("lastName")] if part) or "Unassigned"
    public_description = _html_to_text(public_detail.get("description"))
    job_description = public_description or _first_text(
        item.get("description"),
        item.get("jobDescription"),
        item.get("postingDescription"),
        item.get("descriptionHtml"),
    )
    description = job_description or f"{title} in {department}. BambooHR status: {status}. Location: {location}."
    return BambooHRJob(
        id=f"bamboohr-job-{job_id}",
        bamboo_job_id=job_id,
        title=title,
        department=department,
        location=location,
        status=status,
        hiring_lead=hiring_lead,
        posted_at=_dt(item.get("postedDate")),
        candidate_count=int(item.get("totalApplicantsCount") or 0),
        new_candidate_count=int(item.get("newApplicantsCount") or 0),
        description=description,
        posting_url=str(public_detail.get("jobOpeningShareUrl") or item.get("postingUrl") or ""),
        requirements=_requirements_from_text(title, job_description),
    )


def _answer_text(item: dict[str, Any]) -> str:
    question = _first_text(item.get("question"), item.get("label"))
    answer = _first_text(item.get("answer"), item.get("value"))
    if question and answer:
        return f"{question}: {answer}"
    return answer


def _candidate_comparison_text(
    detail: dict[str, Any], applicant: dict[str, Any]
) -> CandidateComparisonText:
    resume_payload = detail.get("resume") if isinstance(detail.get("resume"), dict) else {}
    parsed_resume = _first_text(
        detail.get("resumeText"),
        detail.get("resume_text"),
        detail.get("parsedResumeText"),
        detail.get("resumePlainText"),
        detail.get("resumeContent"),
        resume_payload.get("text"),
        resume_payload.get("plainText"),
        resume_payload.get("parsedText"),
    )
    if parsed_resume:
        return CandidateComparisonText(
            text=parsed_resume,
            source="bamboohr_attachment",
            status="parsed",
            note="Parsed resume attachment text was available for this application.",
        )

    answers = detail.get("questionsAndAnswers") if isinstance(detail.get("questionsAndAnswers"), list) else []
    answer_text = " ".join(
        text for text in (_answer_text(item) for item in answers if isinstance(item, dict)) if text
    )
    application_text = _compact_join(
        answer_text,
        detail.get("coverLetter"),
        detail.get("applicationReferences"),
        detail.get("desiredSalary"),
        applicant.get("linkedinUrl"),
        applicant.get("websiteUrl"),
    )
    if application_text:
        return CandidateComparisonText(
            text=application_text,
            source="bamboohr_application",
            status="partial",
            note="Parsed resume attachment text is not available yet; using BambooHR application/profile text.",
        )

    return CandidateComparisonText(
        text="",
        source="fallback",
        status="missing",
        note="No resume attachment text or BambooHR application answers were available for comparison.",
    )


def _applicant_from_bamboohr(summary: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
    applicant = detail.get("applicant") if isinstance(detail.get("applicant"), dict) else summary.get("applicant", {})
    if isinstance(applicant, dict):
        return applicant
    return {}


def _candidate_from_bamboohr(
    summary: dict[str, Any],
    detail: dict[str, Any],
    job: BambooHRJob,
    *,
    applicant: dict[str, Any] | None = None,
    comparison_text: CandidateComparisonText | None = None,
) -> CandidateApplication:
    applicant = applicant or _applicant_from_bamboohr(summary, detail)
    first = str(applicant.get("firstName") or "")
    last = str(applicant.get("lastName") or "")
    name = " ".join(part for part in [first, last] if part) or f"Candidate {summary.get('id')}"
    address = applicant.get("address") if isinstance(applicant.get("address"), dict) else {}
    location = _compact_join(
        address.get("city"),
        address.get("state") or address.get("stateText") or address.get("stateAbbrev"),
        address.get("country"),
    )
    comparison_text = comparison_text or _candidate_comparison_text(detail, applicant)
    comment_count = int(detail.get("commentCount") or 0)
    email_count = int(detail.get("emailCount") or 0)
    status_payload = detail.get("status") if isinstance(detail.get("status"), dict) else summary.get("status", {})
    current_status = _label(status_payload, "Unknown")
    return CandidateApplication(
        id=f"bamboohr-app-{summary.get('id') or detail.get('id')}",
        bamboo_application_id=int(summary.get("id") or detail.get("id") or 0),
        bamboo_candidate_id=int(applicant.get("id") or 0),
        job_id=job.id,
        candidate_name=name,
        email=str(applicant.get("email") or ""),
        phone=str(applicant.get("phoneNumber") or ""),
        location=location,
        source=str(applicant.get("source") or "BambooHR"),
        status=current_status,
        rating=detail.get("rating") or summary.get("rating"),
        applied_at=_dt(detail.get("appliedDate") or summary.get("appliedDate")),
        resume_text=comparison_text.text,
        resume_text_source=comparison_text.source,
        resume_parse_status=comparison_text.status,
        resume_parse_note=comparison_text.note,
        resume_parsed_draft=comparison_text.parsed_draft,
        signals=[
            CandidateSignal(source="status", label="BambooHR status", value=current_status),
            CandidateSignal(source="comment", label="Comment count", value=f"{comment_count} comments"),
            CandidateSignal(source="comment", label="Email count", value=f"{email_count} emails"),
        ],
    )


def _requirements_from_text(*parts: str) -> list[JobRequirement]:
    title = _strip_markup(parts[0] if parts else "")
    description = str(parts[-1] if parts else "")
    structured = _requirements_from_description(description)
    if structured:
        return structured
    description = _strip_markup(description)
    text = f"{title} {description}".casefold()
    ignored = {
        "bamboohr",
        "status",
        "location",
        "remote",
        "unspecified",
        "france",
        "provence",
        "marseille",
        "lahore",
        "pakistan",
        "hiring",
        "manager",
        "candidate",
        "application",
        "experience",
        "open",
        "filled",
        "draft",
        "hold",
    }
    title_tokens = [
        token
        for token in re.split(r"[^a-z0-9+#.]+", title.casefold())
        if len(token) >= 4 and token not in ignored
    ]
    description_tokens = [
        token
        for token in re.split(r"[^a-z0-9+#.]+", text)
        if len(token) >= 5 and token not in ignored
    ]
    requirements: list[JobRequirement] = []

    for token in title_tokens[:3]:
        requirements.append(
            JobRequirement(
                label=f"{token.title()} role experience",
                keywords=[token, token.rstrip("s")],
            )
        )

    if "manager" in title.casefold() or "lead" in title.casefold():
        requirements.append(
            JobRequirement(
                label="Leadership or ownership experience",
                keywords=["managed", "manager", "led", "lead", "owned", "ownership"],
            )
        )

    for token in description_tokens:
        if token not in title_tokens and len(requirements) < 6:
            requirements.append(
                JobRequirement(
                    label=f"{token.title()} experience",
                    keywords=[token, token.rstrip("s")],
                    importance="preferred",
                )
            )

    if not requirements:
        requirements.append(
            JobRequirement(
                label=f"{title or 'Role'} experience",
                keywords=title_tokens or ["experience"],
            )
        )

    deduped: list[JobRequirement] = []
    seen: set[str] = set()
    for requirement in requirements:
        key = requirement.label.casefold()
        if key not in seen:
            seen.add(key)
            deduped.append(requirement)
    return deduped[:6]


def _requirements_from_description(description: str) -> list[JobRequirement]:
    lines = [line.strip(" -*•\t") for line in description.splitlines() if line.strip(" -*•\t")]
    if not lines:
        return []

    section = ""
    required_lines: list[tuple[str, str]] = []
    preferred_lines: list[tuple[str, str]] = []
    stop_markers = (
        "what you'll love",
        "benefits",
        "about us",
        "company culture",
        "equal opportunity",
    )
    wanted_markers = (
        "responsibilities",
        "what you'll do",
        "what you need",
        "minimum qualifications",
        "qualifications",
        "requirements",
    )
    for line in lines:
        lowered = line.casefold().rstrip(":")
        if any(marker in lowered for marker in wanted_markers):
            section = lowered
            continue
        if section and any(marker in lowered for marker in stop_markers):
            section = ""
            continue
        if section and _looks_like_requirement_line(line):
            importance = "required" if any(token in section for token in ("need", "minimum", "qualification", "requirement")) else "preferred"
            if importance == "required":
                required_lines.append((line, importance))
            else:
                preferred_lines.append((line, importance))

    requirements: list[JobRequirement] = []
    for line, importance in [*required_lines[:4], *preferred_lines[:6]]:
        keywords = _requirement_keywords(line)
        if keywords:
            requirements.append(
                JobRequirement(label=_clip_requirement_label(line), keywords=keywords, importance=importance)
            )
    return requirements[:8]


def _looks_like_requirement_line(line: str) -> bool:
    lowered = line.casefold()
    if len(line) < 8 or len(line) > 220:
        return False
    if any(token in lowered for token in ("our ideal", "integral contributor", "you'll be working", "if you get")):
        return False
    if lowered.endswith(".") and len(line.split()) > 18:
        return False
    return any(
        token in lowered
        for token in (
            "experience",
            "proficient",
            "manage",
            "analyze",
            "develop",
            "oversee",
            "understand",
            "increase",
            "strategy",
            "marketing",
            "sales",
            "seo",
            "salesforce",
            "marketo",
            "budget",
            "brand",
            "campaign",
            "team",
        )
    )


def _requirement_keywords(line: str) -> list[str]:
    stop = {
        "with",
        "and",
        "the",
        "for",
        "your",
        "you",
        "will",
        "have",
        "need",
        "years",
        "experience",
        "proficient",
        "our",
        "ideal",
        "integral",
        "contributor",
        "company",
    }
    phrases = re.findall(r"[A-Z][A-Za-z0-9+#.]+(?:\s+[A-Z][A-Za-z0-9+#.]+)*", line)
    tokens = [
        token
        for token in re.split(r"[^A-Za-z0-9+#.]+", line)
        if len(token) >= 4 and token.casefold() not in stop
    ]
    keywords: list[str] = []
    for value in [*phrases, *tokens]:
        normalized = value.strip(" .,:;()[]")
        if normalized and normalized.casefold() not in [item.casefold() for item in keywords]:
            keywords.append(normalized)
    return keywords[:10]


def _clip_requirement_label(line: str) -> str:
    line = re.sub(r"\s+", " ", line).strip(" .")
    if len(line) <= 120:
        return line
    return f"{line[:117].rsplit(' ', 1)[0]}..."
