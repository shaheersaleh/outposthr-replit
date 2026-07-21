from __future__ import annotations

from pydantic import Field

from .models import ApiModel


class ResumeContact(ApiModel):
    email: str = Field(min_length=1, max_length=320)
    phone: str = Field(default="", max_length=100)
    linkedin: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=300)
    website: str = Field(default="", max_length=500)
    show_phone: bool = True
    show_linkedin: bool = True


class ResumeVisibility(ApiModel):
    summary: bool = True
    experience: bool = True
    projects: bool = True
    education: bool = True
    skills: bool = True
    additional_sections: bool = True


class ResumeExperience(ApiModel):
    id: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=300)
    title: str = Field(default="", max_length=300)
    dates: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=5_000)
    highlights: list[str] = Field(default_factory=list, max_length=20)


class ResumeProject(ApiModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=300)
    role: str = Field(default="", max_length=300)
    dates: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5_000)
    url: str = Field(default="", max_length=500)


class ResumeEducation(ApiModel):
    id: str = Field(min_length=1, max_length=200)
    institution: str = Field(min_length=1, max_length=300)
    degree: str = Field(default="", max_length=300)
    dates: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=5_000)


class ResumeAdditionalSection(ApiModel):
    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    items: list[str] = Field(default_factory=list, max_length=50)


class ResumeDraft(ApiModel):
    headline: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=5_000)
    contact: ResumeContact
    visibility: ResumeVisibility
    skills: list[str] = Field(default_factory=list, max_length=100)
    experiences: list[ResumeExperience] = Field(default_factory=list, max_length=30)
    projects: list[ResumeProject] = Field(default_factory=list, max_length=30)
    education: list[ResumeEducation] = Field(default_factory=list, max_length=30)
    additional_sections: list[ResumeAdditionalSection] = Field(
        default_factory=list, max_length=20
    )
