from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, model_validator

from ..models import ApiModel


ScoreBand = Literal["strong", "qualified", "review", "low"]
DraftWritebackType = Literal["comment", "status"]
ResumeParseStatus = Literal["parsed", "partial", "missing", "failed"]
ResumeTextSource = Literal[
    "demo_resume",
    "bamboohr_attachment",
    "bamboohr_application",
    "fallback",
]
AnalysisConfidence = Literal["high", "medium", "low"]


class BambooHREndpoint(ApiModel):
    purpose: str = Field(min_length=1, max_length=200)
    method: Literal["GET", "POST"]
    path: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=80)


class JobRequirement(ApiModel):
    label: str = Field(min_length=1, max_length=160)
    importance: Literal["required", "preferred"] = "required"
    keywords: list[str] = Field(default_factory=list, max_length=20)


class BambooHRJob(ApiModel):
    id: str
    bamboo_job_id: int
    title: str
    department: str
    location: str
    status: str
    hiring_lead: str
    posted_at: datetime
    candidate_count: int = Field(ge=0)
    new_candidate_count: int = Field(ge=0)
    description: str
    posting_url: str = ""
    requirements: list[JobRequirement] = Field(default_factory=list, max_length=40)


class CandidateSignal(ApiModel):
    source: Literal["resume", "assessment", "interview", "rating", "comment", "status"]
    label: str
    value: str
    sentiment: Literal["positive", "neutral", "concern"] = "neutral"


class DimensionScore(ApiModel):
    name: str
    score: int = Field(ge=0, le=100)
    rationale: str


class RequirementAssessment(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    normalized_name: str = Field(min_length=1, max_length=200)
    category: Literal[
        "technical_skill",
        "tool_or_platform",
        "domain_knowledge",
        "responsibility",
        "professional_experience",
        "seniority",
        "education_or_certification",
        "soft_skill",
    ] = "responsibility"
    importance: Literal["required", "preferred"] = "required"
    status: Literal["matched", "partial", "missing", "not_applicable"]
    source_text: str = Field(default="", max_length=500)
    evidence: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=500)


class CandidateAnalysis(ApiModel):
    overall_score: int = Field(ge=0, le=100)
    band: ScoreBand
    confidence: AnalysisConfidence = "medium"
    dimension_scores: list[DimensionScore]
    requirement_assessments: list[RequirementAssessment] = Field(default_factory=list)
    matched_resume_evidence: list[str]
    missing_job_requirements: list[str]
    risks_or_concerns: list[str]
    limitations: list[str] = Field(default_factory=list, max_length=10)
    signal_summary: str
    suggested_next_action: str
    interview_questions: list[str]


class CandidateApplication(ApiModel):
    id: str
    bamboo_application_id: int
    bamboo_candidate_id: int
    job_id: str
    candidate_name: str
    email: str
    phone: str = ""
    location: str = ""
    source: str
    status: str
    rating: int | None = Field(default=None, ge=1, le=5)
    applied_at: datetime
    resume_text: str = ""
    resume_text_source: ResumeTextSource = "fallback"
    resume_parse_status: ResumeParseStatus = "missing"
    resume_parse_note: str = Field(
        default="No parsed resume text is available for this application.",
        max_length=500,
    )
    resume_parsed_draft: dict[str, Any] | None = None
    resume_text_length: int = Field(default=0, ge=0)
    signals: list[CandidateSignal]
    analysis: CandidateAnalysis | None = None

    @model_validator(mode="after")
    def update_resume_text_length(self):
        self.resume_text_length = len(self.resume_text.strip())
        return self


class ScoreRun(ApiModel):
    id: str
    job_id: str
    status: Literal["completed"] = "completed"
    scored_candidate_count: int = Field(ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    model: str = "deterministic-mvp"


class ScoreWeights(ApiModel):
    resume: int = Field(default=35, ge=0, le=100)
    required: int = Field(default=30, ge=0, le=100)
    preferred: int = Field(default=15, ge=0, le=100)
    rating: int = Field(default=10, ge=0, le=100)
    signals: int = Field(default=10, ge=0, le=100)


class ScoreCandidatesResponse(ApiModel):
    score_run: ScoreRun
    job: BambooHRJob
    candidates: list[CandidateApplication]


class DraftWritebackRequest(ApiModel):
    application_id: str
    writeback_type: DraftWritebackType
    body: str = Field(min_length=1, max_length=2_000)
    bamboo_status_id: int | None = None


class BambooHRIntegrationSetupRequest(ApiModel):
    company_domain: str = Field(default="", max_length=120)
    api_key: str = Field(min_length=1, max_length=500)


class DraftWritebackRecord(ApiModel):
    id: str
    application_id: str
    writeback_type: DraftWritebackType
    body: str
    bamboo_status_id: int | None = None
    status: Literal["drafted", "confirmed", "canceled"] = "drafted"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    confirmation_required: bool = True


class OutpostHRWorkspace(ApiModel):
    integration_mode: Literal["demo", "bamboohr"] = "demo"
    design_principle: str
    bamboohr_endpoints: list[BambooHREndpoint]
    jobs: list[BambooHRJob]
    candidates: list[CandidateApplication]
    writebacks: list[DraftWritebackRecord] = Field(default_factory=list)
