from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx

from ..config import Settings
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
    ScoreRun,
)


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
        signals=[
            {"source": "interview", "label": "Recruiter screen", "value": "Strong calibration language", "sentiment": "positive"},
        ],
    ),
]


WRITEBACKS: list[DraftWritebackRecord] = []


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
    client = BambooHRClient(settings)
    jobs_payload = await client.get(
        "/api/v1/applicant_tracking/jobs",
        params={"statusGroups": "DRAFT_AND_OPEN"},
    )
    jobs = [_job_from_bamboohr(item) for item in _ensure_list(jobs_payload)]
    applications: list[CandidateApplication] = []

    for job in jobs:
        apps_payload = await client.get(
            "/api/v1/applicant_tracking/applications",
            params={"jobId": job.bamboo_job_id, "applicationStatus": "ALL"},
        )
        summaries = apps_payload.get("applications", []) if isinstance(apps_payload, dict) else []
        for summary in summaries:
            if not isinstance(summary, dict) or not summary.get("id"):
                continue
            detail = await client.get(f"/api/v1/applicant_tracking/applications/{summary['id']}")
            applications.append(score_candidate(_candidate_from_bamboohr(summary, detail, job), job))

    return OutpostHRWorkspace(
        integration_mode="bamboohr",
        design_principle="Enhance BambooHR Hiring in place; do not ask HR to manage a separate daily dashboard.",
        bamboohr_endpoints=BAMBOOHR_ATS_ENDPOINTS,
        jobs=[
            job.model_copy(
                update={
                    "candidate_count": sum(1 for candidate in applications if candidate.job_id == job.id),
                    "new_candidate_count": sum(
                        1 for candidate in applications
                        if candidate.job_id == job.id and candidate.status.casefold() == "new"
                    ),
                }
            )
            for job in jobs
        ],
        candidates=applications,
        writebacks=WRITEBACKS,
    )


def job_for_candidate(candidate: CandidateApplication) -> BambooHRJob:
    return next(job for job in DEMO_JOBS if job.id == candidate.job_id)


def candidates_for_job(job_id: str) -> list[CandidateApplication]:
    job = get_job(job_id)
    return [score_candidate(candidate, job) for candidate in DEMO_CANDIDATES if candidate.job_id == job_id]


def get_job(job_id: str) -> BambooHRJob:
    for job in DEMO_JOBS:
        if job.id == job_id:
            return job
    raise KeyError(job_id)


def score_job(job_id: str):
    job = get_job(job_id)
    candidates = candidates_for_job(job_id)
    return {
        "scoreRun": ScoreRun(
            id=f"run-{uuid4().hex[:12]}",
            job_id=job.id,
            scored_candidate_count=len(candidates),
        ),
        "job": job,
        "candidates": candidates,
    }


async def score_job_for_settings(job_id: str, settings: Settings | None = None):
    if settings and settings.outposthr_integration_mode == "bamboohr":
        state = await bamboohr_workspace(settings)
        job = next((item for item in state.jobs if item.id == job_id), None)
        if not job:
            raise KeyError(job_id)
        candidates = [candidate for candidate in state.candidates if candidate.job_id == job_id]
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
    return score_job(job_id)


def score_candidate(candidate: CandidateApplication, job: BambooHRJob) -> CandidateApplication:
    resume = candidate.resume_text.casefold()
    matched = []
    missing = []
    required_hits = 0
    preferred_hits = 0

    for requirement in job.requirements:
        hit = any(keyword.casefold() in resume for keyword in requirement.keywords)
        if hit:
            if requirement.importance == "required":
                required_hits += 1
            else:
                preferred_hits += 1
            matched.append(f"{candidate.candidate_name}'s resume supports: {requirement.label}.")
        else:
            missing.append(requirement.label)

    required_total = max(1, sum(1 for item in job.requirements if item.importance == "required"))
    preferred_total = max(1, sum(1 for item in job.requirements if item.importance == "preferred"))
    skills_score = round((required_hits / required_total) * 100)
    experience_score = 88 if "eight years" in resume or "six years" in resume else 68 if "five years" in resume else 55
    signal_score = _signal_score(candidate)
    rating_score = 50 if candidate.rating is None else min(100, candidate.rating * 20)
    overall = round(skills_score * 0.45 + experience_score * 0.25 + signal_score * 0.2 + rating_score * 0.1)

    analysis = CandidateAnalysis(
        overall_score=overall,
        band=_band(overall),
        dimension_scores=[
            DimensionScore(name="Requirement match", score=skills_score, rationale=f"{required_hits} of {required_total} required signals matched."),
            DimensionScore(name="Experience depth", score=experience_score, rationale="Estimated from resume seniority and domain language."),
            DimensionScore(name="Assessment and interview signals", score=signal_score, rationale="Positive and concern signals from BambooHR notes are weighted conservatively."),
            DimensionScore(name="BambooHR rating", score=rating_score, rationale="Uses the available BambooHR 1-5 candidate rating when present."),
        ],
        matched_resume_evidence=matched[:6],
        missing_job_requirements=missing,
        risks_or_concerns=_risks(candidate, missing),
        signal_summary=_signal_summary(candidate),
        suggested_next_action=_next_action(overall),
        interview_questions=_questions(job, missing),
    )
    return candidate.model_copy(update={"analysis": analysis})


def draft_writeback(request: DraftWritebackRequest) -> DraftWritebackRecord:
    record = DraftWritebackRecord(id=f"draft-{uuid4().hex[:12]}", **request.model_dump())
    WRITEBACKS.insert(0, record)
    return record


def _signal_score(candidate: CandidateApplication) -> int:
    score = 70
    for signal in candidate.signals:
        if signal.sentiment == "positive":
            score += 10
        elif signal.sentiment == "concern":
            score -= 14
    return max(0, min(100, score))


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


def _signal_summary(candidate: CandidateApplication) -> str:
    if not candidate.signals:
        return "No assessment, interview, rating, or comment signals are available yet."
    return " ".join(f"{signal.label}: {signal.value}." for signal in candidate.signals)


def _next_action(score: int) -> str:
    if score >= 85:
        return "Advance to hiring manager review and keep the status recommendation as a draft until HR confirms."
    if score >= 72:
        return "Schedule a focused follow-up interview around the missing requirements."
    if score >= 58:
        return "Keep in review and ask for targeted evidence before moving forward."
    return "Do not advance without additional evidence from HR-confirmed screening."


def _questions(job: BambooHRJob, missing: list[str]) -> list[str]:
    prompts = [
        f"Tell us about a recent project that maps closely to {job.title}.",
        "Which BambooHR or ATS workflows have you personally administered?",
    ]
    prompts.extend(f"Can you walk through your experience with {item.lower()}?" for item in missing[:2])
    return prompts[:4]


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


def _ensure_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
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


def _job_from_bamboohr(item: dict[str, Any]) -> BambooHRJob:
    job_id = int(item.get("id") or 0)
    title = _label(item.get("title"), "Untitled BambooHR job")
    department = _label(item.get("department"), "Hiring")
    location = _label(item.get("location"), "Remote or unspecified")
    status = _label(item.get("status"), "Open")
    lead = item.get("hiringLead") if isinstance(item.get("hiringLead"), dict) else {}
    hiring_lead = " ".join(part for part in [lead.get("firstName"), lead.get("lastName")] if part) or "Unassigned"
    description = f"{title} in {department}. BambooHR status: {status}. Location: {location}."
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
        requirements=_requirements_from_text(title, department, description),
    )


def _candidate_from_bamboohr(
    summary: dict[str, Any], detail: dict[str, Any], job: BambooHRJob
) -> CandidateApplication:
    applicant = detail.get("applicant") if isinstance(detail.get("applicant"), dict) else summary.get("applicant", {})
    if not isinstance(applicant, dict):
        applicant = {}
    first = str(applicant.get("firstName") or "")
    last = str(applicant.get("lastName") or "")
    name = " ".join(part for part in [first, last] if part) or f"Candidate {summary.get('id')}"
    answers = detail.get("questionsAndAnswers") if isinstance(detail.get("questionsAndAnswers"), list) else []
    answer_text = " ".join(
        f"{_label(item.get('question'))}: {_label(item.get('answer'))}"
        for item in answers
        if isinstance(item, dict)
    )
    resume_text = " ".join(
        part
        for part in [
            answer_text,
            str(detail.get("applicationReferences") or ""),
            str(detail.get("desiredSalary") or ""),
            str(applicant.get("linkedinUrl") or ""),
            str(applicant.get("websiteUrl") or ""),
        ]
        if part
    ) or "No resume text extracted yet. Resume file download/parsing is the next integration step."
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
        source=str(applicant.get("source") or "BambooHR"),
        status=current_status,
        rating=detail.get("rating") or summary.get("rating"),
        applied_at=_dt(detail.get("appliedDate") or summary.get("appliedDate")),
        resume_text=resume_text,
        signals=[
            CandidateSignal(source="status", label="BambooHR status", value=current_status),
            CandidateSignal(source="comment", label="Comment count", value=f"{comment_count} comments"),
            CandidateSignal(source="comment", label="Email count", value=f"{email_count} emails"),
        ],
    )


def _requirements_from_text(*parts: str) -> list[JobRequirement]:
    text = " ".join(parts).casefold()
    keywords = [word.strip(".,:;()[]") for word in text.split() if len(word.strip(".,:;()[]")) > 4]
    return [
        JobRequirement(label="Relevant role experience", keywords=keywords[:8] or ["experience"]),
        JobRequirement(label="Evidence in BambooHR application answers", keywords=["experience", "project", "managed", "built", "led"]),
        JobRequirement(label="Hiring-stage signal strength", keywords=["interview", "assessment", "scorecard", "comment"], importance="preferred"),
    ]
