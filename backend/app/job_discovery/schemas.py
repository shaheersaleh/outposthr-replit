from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import Field, field_validator

from ..models import ApiModel


class ScrapeRunStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    partial = "partial"
    failed = "failed"


class ScrapeRunCreate(ApiModel):
    keywords: list[str] = Field(default_factory=list, max_length=5)
    location: str | None = Field(default=None, max_length=300)

    @field_validator("keywords", mode="before")
    @classmethod
    def clean_keywords(cls, value: Any) -> Any:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        unique: dict[str, str] = {}
        for item in value:
            if isinstance(item, str) and item.strip():
                cleaned = " ".join(item.split())
                unique.setdefault(cleaned.casefold(), cleaned)
        return list(unique.values())

    @field_validator("location", mode="before")
    @classmethod
    def clean_location(cls, value: Any) -> Any:
        if isinstance(value, str):
            return " ".join(value.split()) or None
        return value


class ScrapeRun(ApiModel):
    id: UUID
    source: str
    status: ScrapeRunStatus
    keywords: list[str]
    location: str | None = None
    locations: list[str] = Field(default_factory=list)
    workplace: str = "unknown"
    found_count: int
    inserted_count: int
    updated_count: int
    skipped_count: int
    error_count: int
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    cooldown_seconds: int = 180


class LinkedInJob(ApiModel):
    external_id: str
    source_url: str
    application_url: str | None = None
    company_name: str
    title: str
    description: str | None = None
    location_text: str | None = None
    workplace: str = "unknown"
    employment_type: str | None = None
    posted_at: datetime | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)
