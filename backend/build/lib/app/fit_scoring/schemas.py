from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field

from ..models import ApiModel


class FitRoute(str, Enum):
    strong_match = "strong_match"
    tailoring_recommended = "tailoring_recommended"
    sub_threshold = "sub_threshold"


class MatchedSkill(ApiModel):
    skill: str = Field(min_length=1, max_length=200)
    evidence: list[str] = Field(default_factory=list, max_length=10)


class MissingSkill(ApiModel):
    skill: str = Field(min_length=1, max_length=200)
    importance: Literal["required", "preferred"]
    rationale: str = Field(min_length=1, max_length=500)
    user_friendly_reason: str = Field(
        default="",
        max_length=700,
        description=(
            "Plain-language explanation of why this gap matters to a non-technical "
            "candidate, written for skill-gap analytics rather than a single job card."
        ),
    )
    recommended_action: str = Field(
        default="",
        max_length=700,
        description=(
            "Specific, actionable next step for improving this exact skill gap. "
            "Avoid generic wording and tailor it to the skill."
        ),
    )
    evidence_gap_type: Literal[
        "missing_skill",
        "missing_project",
        "missing_professional_experience",
        "missing_seniority",
        "missing_domain_experience",
        "missing_education_or_certification",
    ] = "missing_skill"
    learning_priority: Literal["focus_now", "near_term", "optional"] = "near_term"


class RequirementAssessment(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    normalized_name: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "Canonical lowercase name for aggregation, e.g. 'react', "
            "'microservices', 'aws', 'professional software engineering experience'."
        ),
    )
    category: Literal[
        "technical_skill",
        "tool_or_platform",
        "domain_knowledge",
        "responsibility",
        "professional_experience",
        "seniority",
        "education_or_certification",
        "soft_skill",
    ]
    importance: Literal["required", "preferred"]
    status: Literal["matched", "partial", "missing", "not_applicable"]
    source_text: str = Field(
        default="",
        max_length=500,
        description="Short excerpt or paraphrase of the job requirement.",
    )
    evidence: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Resume evidence when status is matched or partial.",
    )
    rationale: str = Field(min_length=1, max_length=500)
    user_friendly_reason: str = Field(default="", max_length=700)
    recommended_action: str = Field(default="", max_length=700)
    evidence_gap_type: Literal[
        "missing_skill",
        "missing_project",
        "missing_professional_experience",
        "missing_seniority",
        "missing_domain_experience",
        "missing_education_or_certification",
    ] = "missing_skill"
    learning_priority: Literal["focus_now", "near_term", "optional"] = "near_term"


class FitAssessment(ApiModel):
    skills_score: int = Field(ge=0, le=100)
    experience_score: int = Field(ge=0, le=100)
    role_alignment_score: int = Field(ge=0, le=100)
    education_score: int = Field(ge=0, le=100)
    requirement_assessments: list[RequirementAssessment] = Field(
        default_factory=list,
        max_length=60,
        description=(
            "Structured requirement-by-requirement comparison extracted from the job "
            "and checked against the resume. This is the source of truth for "
            "matched/missing requirement display and skill-gap aggregation."
        ),
    )
    matched_skills: list[MatchedSkill] = Field(default_factory=list, max_length=30)
    missing_skills: list[MissingSkill] = Field(default_factory=list, max_length=30)
    evidence: list[str] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=1, max_length=2_000)


def final_score(assessment: FitAssessment) -> float:
    """Compute the product score from validated, explainable component scores."""

    score = (
        assessment.skills_score * 0.45
        + assessment.experience_score * 0.30
        + assessment.role_alignment_score * 0.20
        + assessment.education_score * 0.05
    )
    return round(score, 2)


def route_for_score(
    score: float, *, strong_threshold: int, tailor_threshold: int
) -> FitRoute:
    if score >= strong_threshold:
        return FitRoute.strong_match
    if score >= tailor_threshold:
        return FitRoute.tailoring_recommended
    return FitRoute.sub_threshold
