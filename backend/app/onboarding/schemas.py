from __future__ import annotations

from typing import Any

from pydantic import EmailStr, Field, field_validator

from ..models import ApiModel


def _empty_to_none(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class ContactInfoDraft(ApiModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    linkedin_url: str | None = Field(default=None, max_length=500)
    website_url: str | None = Field(default=None, max_length=500)

    _normalize_optional_strings = field_validator("*", mode="before")(_empty_to_none)


class EducationDraft(ApiModel):
    institution: str = Field(min_length=1, max_length=300)
    degree: str | None = Field(default=None, max_length=300)
    field_of_study: str | None = Field(default=None, max_length=300)
    start_date: str | None = Field(default=None, max_length=50)
    end_date: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=5_000)

    _normalize_optional_strings = field_validator("*", mode="before")(_empty_to_none)


class WorkExperienceDraft(ApiModel):
    company: str = Field(min_length=1, max_length=300)
    title: str | None = Field(default=None, max_length=300)
    start_date: str | None = Field(default=None, max_length=50)
    end_date: str | None = Field(default=None, max_length=50)
    highlights: list[str] = Field(default_factory=list, max_length=100)

    _normalize_optional_strings = field_validator(
        "company", "title", "start_date", "end_date", mode="before"
    )(_empty_to_none)

    @field_validator("highlights", mode="before")
    @classmethod
    def clean_highlights(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]


class ProjectDraft(ApiModel):
    name: str = Field(min_length=1, max_length=300)
    role: str | None = Field(default=None, max_length=300)
    start_date: str | None = Field(default=None, max_length=50)
    end_date: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=5_000)
    technologies: list[str] = Field(default_factory=list, max_length=100)
    url: str | None = Field(default=None, max_length=500)

    _normalize_optional_strings = field_validator(
        "name", "role", "start_date", "end_date", "description", "url", mode="before"
    )(_empty_to_none)

    @field_validator("technologies", mode="before")
    @classmethod
    def clean_technologies(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        unique: dict[str, str] = {}
        for item in value:
            if isinstance(item, str) and item.strip():
                cleaned = item.strip()
                unique.setdefault(cleaned.casefold(), cleaned)
        return list(unique.values())


class AdditionalSectionDraft(ApiModel):
    title: str = Field(min_length=1, max_length=300)
    items: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("items", mode="before")
    @classmethod
    def clean_items(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]


class TargetPreferencesDraft(ApiModel):
    target_roles: list[str] = Field(default_factory=list, max_length=20)
    preferred_location: str | None = Field(default=None, max_length=300)
    min_match_threshold: int = Field(default=85, ge=50, le=95)

    _normalize_optional_strings = field_validator(
        "preferred_location", mode="before"
    )(_empty_to_none)

    @field_validator("target_roles", mode="before")
    @classmethod
    def clean_target_roles(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        return list(
            dict.fromkeys(
                item.strip()
                for item in value
                if isinstance(item, str) and item.strip()
            )
        )


class ProfileDraft(ApiModel):
    summary: str | None = Field(default=None, max_length=5_000)
    contact_info: ContactInfoDraft = Field(default_factory=ContactInfoDraft)
    education: list[EducationDraft] = Field(default_factory=list, max_length=50)
    work_experience: list[WorkExperienceDraft] = Field(default_factory=list, max_length=100)
    projects: list[ProjectDraft] = Field(default_factory=list, max_length=100)
    skills: list[str] = Field(default_factory=list, max_length=500)
    additional_sections: list[AdditionalSectionDraft] = Field(
        default_factory=list, max_length=50
    )
    target_preferences: TargetPreferencesDraft = Field(
        default_factory=TargetPreferencesDraft
    )

    _normalize_optional_strings = field_validator("summary", mode="before")(
        _empty_to_none
    )

    @field_validator("skills", mode="before")
    @classmethod
    def clean_skills(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        unique: dict[str, str] = {}
        for item in value:
            if isinstance(item, str) and item.strip():
                cleaned = item.strip()
                unique.setdefault(cleaned.casefold(), cleaned)
        return list(unique.values())
