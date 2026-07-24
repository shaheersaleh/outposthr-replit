from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


def to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )


class ProfileFactType(str, Enum):
    personal = "personal"
    education = "education"
    work_experience = "work_experience"
    project = "project"
    skill = "skill"
    target_preference = "target_preference"


class FactSource(str, Enum):
    manual = "manual"
    resume = "resume"
    imported = "import"
    system = "system"


PERSONAL_FACT_LABELS = {
    "full name",
    "contact email",
    "email",
    "phone",
    "phone number",
    "location",
    "portfolio",
    "linkedin",
    "website",
}


def normalize_personal_fact_label(label: str) -> str:
    normalized = " ".join(label.casefold().split())
    aliases = {
        "contact email": "email",
        "phone number": "phone",
    }
    return aliases.get(normalized, normalized)


def _non_empty_text(value: Any, field_name: str, max_length: int = 2_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    if len(value.strip()) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters")
    return value.strip()


def _structured_value(
    value: Any,
    *,
    allowed_fields: set[str],
    required_any: set[str],
    fact_name: str,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{fact_name} value must be a structured object")
    unknown = set(value) - allowed_fields
    if unknown:
        raise ValueError(
            f"{fact_name} value contains unsupported fields: {', '.join(sorted(unknown))}"
        )
    if not any(isinstance(value.get(key), str) and value[key].strip() for key in required_any):
        raise ValueError(
            f"{fact_name} value requires one of: {', '.join(sorted(required_any))}"
        )
    for key, item in value.items():
        if isinstance(item, str):
            _non_empty_text(item, key)
    return value


def validate_profile_fact_value(
    fact_type: ProfileFactType, label: str, value: Any
) -> None:
    normalized_label = normalize_personal_fact_label(label)
    if fact_type == ProfileFactType.personal:
        if normalized_label not in PERSONAL_FACT_LABELS:
            raise ValueError(
                "personal label must be one of: "
                + ", ".join(sorted(PERSONAL_FACT_LABELS))
            )
        _non_empty_text(value, "personal value")
        return

    if fact_type == ProfileFactType.education:
        _structured_value(
            value,
            allowed_fields={
                "institution", "title", "degree", "fieldOfStudy", "startDate",
                "endDate", "description", "body", "location",
            },
            required_any={"institution", "title"},
            fact_name="education",
        )
        return

    if fact_type == ProfileFactType.work_experience:
        structured = _structured_value(
            value,
            allowed_fields={
                "company", "title", "startDate", "endDate", "current",
                "location", "description", "body", "highlights",
            },
            required_any={"company"},
            fact_name="work experience",
        )
        if "current" in structured and not isinstance(structured["current"], bool):
            raise ValueError("current must be a boolean")
        if "highlights" in structured:
            highlights = structured["highlights"]
            if not isinstance(highlights, list):
                raise ValueError("highlights must be a list")
            for highlight in highlights:
                _non_empty_text(highlight, "highlight")
        return

    if fact_type == ProfileFactType.project:
        _structured_value(
            value,
            allowed_fields={
                "name", "title", "description", "body", "url", "role",
                "startDate", "endDate", "technologies",
            },
            required_any={"name", "title"},
            fact_name="project",
        )
        return

    if fact_type == ProfileFactType.skill:
        skill_name = _non_empty_text(value, "skill value", max_length=200)
        if skill_name.casefold() != label.strip().casefold():
            raise ValueError("skill label and value must match")
        return

    if fact_type == ProfileFactType.target_preference:
        if isinstance(value, dict):
            allowed = {"keywords", "locations", "minimumMatchThreshold"}
            unknown = set(value) - allowed
            if unknown:
                raise ValueError(
                    "target preference contains unsupported fields: "
                    + ", ".join(sorted(unknown))
                )
            if not value:
                raise ValueError("target preference value cannot be empty")
            for key in ("keywords", "locations"):
                if key in value:
                    items = value[key]
                    if not isinstance(items, list) or not items:
                        raise ValueError(f"{key} must be a non-empty list")
                    for item in items:
                        _non_empty_text(item, f"{key} item", max_length=200)
            if "minimumMatchThreshold" in value:
                threshold = value["minimumMatchThreshold"]
                if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 50 <= threshold <= 100:
                    raise ValueError("minimumMatchThreshold must be between 50 and 100")
            return
        if "threshold" in normalized_label:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 50 <= value <= 100:
                raise ValueError("minimum match threshold must be between 50 and 100")
            return
        if normalized_label not in {"target role", "preferred location", "keywords"}:
            raise ValueError(
                "target preference label must describe target role, preferred location, keywords, or search preferences"
            )
        _non_empty_text(value, "target preference value")


class JobStatus(str, Enum):
    active = "active"
    closed = "closed"
    ignored = "ignored"
    expired = "expired"


class WorkplaceType(str, Enum):
    remote = "remote"
    hybrid = "hybrid"
    onsite = "onsite"
    unknown = "unknown"


class ApplicationStatus(str, Enum):
    discovered = "discovered"
    scored = "scored"
    tailoring = "tailoring"
    pending_approval = "pending_approval"
    approved = "approved"
    email_drafted = "email_drafted"
    submitting = "submitting"
    needs_action = "needs_action"
    applied = "applied"
    rejected = "rejected"
    failed = "failed"
    withdrawn = "withdrawn"


class InitialApplicationStatus(str, Enum):
    discovered = "discovered"
    scored = "scored"
    tailoring = "tailoring"
    pending_approval = "pending_approval"


class SubmissionMethod(str, Enum):
    automated_form = "automated_form"
    email_draft = "email_draft"
    manual = "manual"


class ActorType(str, Enum):
    system = "system"
    user = "user"
    worker = "worker"
    admin = "admin"


class UserCreate(ApiModel):
    email: EmailStr
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class ProfileFactCreate(ApiModel):
    fact_type: ProfileFactType
    label: str = Field(min_length=1, max_length=200)
    value: Any
    source: FactSource = FactSource.manual
    source_reference: str | None = Field(default=None, max_length=2_000)
    is_verified: bool = True
    sort_order: int = Field(default=0, ge=0)
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def validate_fact(self):
        if not self.is_verified:
            raise ValueError("Only verified profile facts may be stored")
        if self.source != FactSource.manual and not self.source_reference:
            raise ValueError("sourceReference is required for non-manual facts")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("validTo must be on or after validFrom")
        validate_profile_fact_value(self.fact_type, self.label, self.value)
        return self


class ProfileFactUpdate(ApiModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    value: Any | None = None
    source: FactSource | None = None
    source_reference: str | None = Field(default=None, max_length=2_000)
    is_verified: bool | None = None
    sort_order: int | None = Field(default=None, ge=0)
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def reject_unverified_update(self):
        if self.is_verified is False:
            raise ValueError("Only verified profile facts may be stored")
        return self


class JobCreate(ApiModel):
    source: str = Field(min_length=1, max_length=100)
    external_id: str | None = Field(default=None, max_length=500)
    source_url: AnyHttpUrl | None = None
    application_url: AnyHttpUrl | None = None
    company_name: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1)
    location_text: str | None = Field(default=None, max_length=300)
    workplace: WorkplaceType = WorkplaceType.unknown
    employment_type: str | None = Field(default=None, max_length=100)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, min_length=3, max_length=3)
    posted_at: datetime | None = None
    closes_at: datetime | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("salary_currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @model_validator(mode="after")
    def validate_salary(self):
        if self.salary_min is not None and self.salary_max is not None and self.salary_max < self.salary_min:
            raise ValueError("salaryMax must be greater than or equal to salaryMin")
        if (self.salary_min is not None or self.salary_max is not None) and not self.salary_currency:
            raise ValueError("salaryCurrency is required when a salary is supplied")
        return self


class ApplicationCreate(ApiModel):
    user_id: UUID
    job_id: UUID
    status: InitialApplicationStatus = InitialApplicationStatus.discovered
    submission_method: SubmissionMethod | None = None
    raw_match_score: float | None = Field(default=None, ge=0, le=100)
    tailored_match_score: float | None = Field(default=None, ge=0, le=100)
    match_analysis: dict[str, Any] = Field(default_factory=dict)


class ApplicationTransition(ApiModel):
    status: ApplicationStatus
    note: str | None = Field(default=None, min_length=1, max_length=2_000)
    event_type: str = Field(default="application.status_changed", pattern=r"^[a-z][a-z0-9_.-]*$", max_length=100)
    actor_type: ActorType = ActorType.system
    actor_id: UUID | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    failure_code: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_transition(self):
        if self.status == ApplicationStatus.failed and not self.note:
            raise ValueError("note is required when moving to failed")
        if self.actor_type == ActorType.user and not self.actor_id:
            raise ValueError("actorId is required when actorType is user")
        return self


class SkillGapCreate(ApiModel):
    user_id: UUID
    job_id: UUID
    application_id: UUID | None = None
    skill_name: str = Field(min_length=1, max_length=200)
    occurrence_count: int = Field(default=1, gt=0)
    market_demand_percentage: float | None = Field(default=None, ge=0, le=100)
    estimated_score_impact: float | None = Field(default=None, ge=0)
    evidence: list[Any] = Field(default_factory=list)
