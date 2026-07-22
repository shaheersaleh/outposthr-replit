from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from io import BytesIO
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.outposthr.schemas import BambooHRJob, CandidateApplication, CandidateSignal, JobRequirement
from app.outposthr.service import (
    BambooHRClient,
    _candidate_from_fit_assessment,
    _candidate_from_bamboohr,
    candidates_for_job_for_settings,
    _ensure_list,
    _find_office_converter,
    _fit_resume_snapshot,
    _job_from_bamboohr,
    _render_pdf_preview_pages,
    _resume_download_references,
    _resume_text_from_bytes,
    _text_to_pdf_preview,
    score_candidate,
)
from app.fit_scoring.schemas import FitAssessment


def sample_job() -> BambooHRJob:
    return BambooHRJob(
        id="bamboohr-job-42",
        bamboo_job_id=42,
        title="Backend Engineer",
        department="Engineering",
        location="Remote",
        status="Open",
        hiring_lead="Hiring Team",
        posted_at=datetime(2026, 7, 21, tzinfo=timezone.utc),
        candidate_count=1,
        new_candidate_count=1,
        description="Build Python APIs with PostgreSQL.",
        requirements=[
            JobRequirement(label="Python API development", keywords=["python", "api"]),
            JobRequirement(label="PostgreSQL experience", keywords=["postgresql"]),
            JobRequirement(label="Kubernetes", keywords=["kubernetes"], importance="preferred"),
        ],
    )


class OutpostHRServiceTests(unittest.TestCase):
    def test_candidate_with_parsed_resume_text_gets_high_confidence(self) -> None:
        candidate = _candidate_from_bamboohr(
            {"id": 1001},
            {
                "id": 1001,
                "resumeText": "Backend engineer who built Python APIs with PostgreSQL.",
                "applicant": {
                    "id": 501,
                    "firstName": "Avery",
                    "lastName": "Morgan",
                    "email": "avery@example.com",
                    "source": "LinkedIn",
                },
                "status": {"label": "New"},
                "rating": 5,
                "appliedDate": "2026-07-20T10:00:00Z",
            },
            sample_job(),
        )

        scored = score_candidate(candidate, sample_job())

        self.assertEqual(candidate.resume_parse_status, "parsed")
        self.assertEqual(candidate.resume_text_source, "bamboohr_attachment")
        self.assertEqual(scored.analysis.confidence, "high")
        self.assertIn("PostgreSQL experience", scored.analysis.matched_resume_evidence)
        self.assertIn("Python API development", scored.analysis.missing_job_requirements)
        self.assertTrue(
            any("python api development" in question for question in scored.analysis.interview_questions)
        )

    def test_candidate_without_resume_uses_application_text_with_limitations(self) -> None:
        candidate = _candidate_from_bamboohr(
            {"id": 1002},
            {
                "id": 1002,
                "questionsAndAnswers": [
                    {
                        "question": {"label": "Relevant experience"},
                        "answer": "I built production Python APIs and reporting services for hiring operations teams.",
                    }
                ],
                "applicant": {
                    "id": 502,
                    "firstName": "Jordan",
                    "lastName": "Lee",
                    "email": "jordan@example.com",
                },
                "status": {"label": "Phone Screen"},
                "appliedDate": "2026-07-20T10:00:00Z",
            },
            sample_job(),
        )

        scored = score_candidate(candidate, sample_job())

        self.assertEqual(candidate.resume_parse_status, "partial")
        self.assertEqual(candidate.resume_text_source, "bamboohr_application")
        self.assertEqual(scored.analysis.confidence, "medium")
        self.assertTrue(scored.analysis.limitations)

    def test_missing_resume_text_caps_score_and_marks_low_confidence(self) -> None:
        candidate = CandidateApplication(
            id="app-empty",
            bamboo_application_id=1003,
            bamboo_candidate_id=503,
            job_id="bamboohr-job-42",
            candidate_name="Samira Khan",
            email="samira@example.com",
            source="BambooHR",
            status="New",
            rating=5,
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            signals=[
                CandidateSignal(
                    source="interview",
                    label="Recruiter screen",
                    value="Strong communication.",
                    sentiment="positive",
                )
            ],
        )

        scored = score_candidate(candidate, sample_job())

        self.assertLessEqual(scored.analysis.overall_score, 42)
        self.assertEqual(scored.analysis.confidence, "low")
        self.assertTrue(scored.analysis.limitations)
        dimensions = {item.name: item.score for item in scored.analysis.dimension_scores}
        self.assertEqual(dimensions["Education"], 0)
        self.assertEqual(dimensions["Experience"], 0)
        self.assertTrue(
            all(
                item.status == "missing"
                for item in scored.analysis.requirement_assessments
            )
        )

    def test_multi_part_requirement_needs_specific_evidence(self) -> None:
        job = BambooHRJob(
            id="bamboohr-job-99",
            bamboo_job_id=99,
            title="Marketing Manager",
            department="Marketing",
            location="Remote",
            status="Open",
            hiring_lead="Hiring Team",
            posted_at=datetime(2026, 7, 21, tzinfo=timezone.utc),
            candidate_count=1,
            new_candidate_count=1,
            description="Proficient with Marketo, Salesforce, and SEO.",
            requirements=[
                JobRequirement(
                    label="Proficient with Marketo, Salesforce, and SEO",
                    keywords=["Proficient", "Marketo", "Salesforce", "SEO"],
                )
            ],
        )
        candidate = CandidateApplication(
            id="app-marketing",
            bamboo_application_id=1004,
            bamboo_candidate_id=504,
            job_id=job.id,
            candidate_name="Marc Garnier",
            email="marc@example.com",
            source="BambooHR",
            status="Reviewed",
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            resume_text="Marketing manager with Salesforce campaign reporting experience.",
            resume_text_source="bamboohr_attachment",
            resume_parse_status="parsed",
            signals=[],
        )

        scored = score_candidate(candidate, job)

        assessment = scored.analysis.requirement_assessments[0]
        self.assertEqual(assessment.status, "partial")
        self.assertIn(
            "Proficient with Marketo, Salesforce, and SEO",
            scored.analysis.missing_job_requirements,
        )

    def test_fit_assessment_adapter_uses_requirement_evidence_without_contact_header(self) -> None:
        candidate = CandidateApplication(
            id="app-ai",
            bamboo_application_id=1005,
            bamboo_candidate_id=505,
            job_id="bamboohr-job-42",
            candidate_name="Marc Garnier",
            email="marc@example.com",
            phone="+33 4 567 4321",
            source="BambooHR",
            status="Reviewed",
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            resume_text="Marc Garnier marc@example.com +33 4 567 4321\nManaged Marketo campaigns.",
            resume_text_source="bamboohr_attachment",
            resume_parse_status="parsed",
            signals=[],
        )
        assessment = FitAssessment.model_validate(
            {
                "skillsScore": 82,
                "experienceScore": 76,
                "roleAlignmentScore": 80,
                "educationScore": 100,
                "requirementAssessments": [
                    {
                        "name": "Marketo campaign management",
                        "normalizedName": "marketo campaign management",
                        "category": "tool_or_platform",
                        "importance": "required",
                        "status": "matched",
                        "sourceText": "Proficient with Marketo",
                        "evidence": ["Managed Marketo campaigns."],
                        "rationale": "The resume explicitly shows Marketo campaign work.",
                    }
                ],
                "matchedSkills": [
                    {"skill": "Marketo campaign management", "evidence": ["Managed Marketo campaigns."]}
                ],
                "missingSkills": [],
                "evidence": ["Managed Marketo campaigns."],
                "rationale": "Strong fit for the core marketing automation requirement.",
            }
        )

        scored = _candidate_from_fit_assessment(candidate, sample_job(), assessment)

        matched = scored.analysis.requirement_assessments[0]
        self.assertEqual(matched.status, "matched")
        self.assertEqual(matched.evidence, ["Managed Marketo campaigns."])
        self.assertNotIn("marc@example.com", " ".join(matched.evidence))

    def test_fit_assessment_adapter_downgrades_generic_summary_evidence(self) -> None:
        candidate = CandidateApplication(
            id="app-summary",
            bamboo_application_id=1006,
            bamboo_candidate_id=506,
            job_id="bamboohr-job-42",
            candidate_name="Marc Garnier",
            email="marc@example.com",
            source="BambooHR",
            status="Reviewed",
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            resume_text_source="bamboohr_attachment",
            resume_parse_status="parsed",
            signals=[],
        )
        assessment = FitAssessment.model_validate(
            {
                "skillsScore": 90,
                "experienceScore": 80,
                "roleAlignmentScore": 80,
                "educationScore": 100,
                "requirementAssessments": [
                    {
                        "name": "Proficient with Marketo, Salesforce, and SEO",
                        "normalizedName": "marketo salesforce seo",
                        "category": "tool_or_platform",
                        "importance": "required",
                        "status": "matched",
                        "sourceText": "Proficient with Marketo, Salesforce, and SEO",
                        "evidence": [
                            "Summary: Highly skilled marketing professional with years of experience."
                        ],
                        "rationale": "The summary is related.",
                    }
                ],
                "matchedSkills": [],
                "missingSkills": [],
                "evidence": [],
                "rationale": "Assessment.",
            }
        )

        scored = _candidate_from_fit_assessment(candidate, sample_job(), assessment)

        requirement = scored.analysis.requirement_assessments[0]
        self.assertEqual(requirement.name, "Marketo, Salesforce, and SEO")
        self.assertEqual(requirement.status, "partial")
        self.assertEqual(requirement.evidence, [])

    def test_fit_resume_snapshot_accepts_optional_parsed_resume_fields(self) -> None:
        candidate = CandidateApplication(
            id="app-parsed",
            bamboo_application_id=1007,
            bamboo_candidate_id=507,
            job_id="bamboohr-job-42",
            candidate_name="Marc Garnier",
            email="marc@example.com",
            source="BambooHR",
            status="Reviewed",
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            resume_text_source="bamboohr_attachment",
            resume_parse_status="parsed",
            resume_parsed_draft={
                "summary": "Generic summary should not be sent to fit scoring.",
                "contactInfo": {"fullName": "Marc Garnier", "email": "marc@example.com"},
                "education": [
                    {
                        "institution": "University of Paris",
                        "degree": "Marketing management",
                        "fieldOfStudy": None,
                    }
                ],
                "workExperience": [
                    {
                        "company": "SOFTWARE COMPANY",
                        "title": "Marketing Manager",
                        "startDate": "September 2014",
                        "endDate": "To Present",
                        "highlights": ["Oversaw annual budget for email campaigns."],
                    }
                ],
                "projects": [],
                "skills": ["Marketo", "Salesforce", "SEO"],
                "additionalSections": [],
                "targetPreferences": {},
            },
            signals=[],
        )

        snapshot = _fit_resume_snapshot(candidate)

        self.assertEqual(snapshot["summary"], "")
        self.assertEqual(snapshot["education"][0]["fieldOfStudy"], "")
        self.assertEqual(snapshot["skills"], ["Marketo", "Salesforce", "SEO"])

    def test_cached_ai_analysis_is_not_rescored_by_fallback(self) -> None:
        candidate = CandidateApplication(
            id="app-cached-ai",
            bamboo_application_id=1008,
            bamboo_candidate_id=508,
            job_id="bamboohr-job-42",
            candidate_name="Marc Garnier",
            email="marc@example.com",
            source="BambooHR",
            status="Reviewed",
            applied_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            resume_text="Generic fallback text that would not produce the AI score.",
            resume_text_source="bamboohr_attachment",
            resume_parse_status="parsed",
            signals=[],
            analysis={
                "overallScore": 88,
                "band": "strong",
                "confidence": "high",
                "dimensionScores": [
                    {"name": "Skills", "score": 85, "rationale": "AI score"},
                    {"name": "Experience", "score": 90, "rationale": "AI score"},
                    {"name": "Role", "score": 90, "rationale": "AI score"},
                    {"name": "Education", "score": 100, "rationale": "AI score"},
                ],
                "matchedResumeEvidence": ["Marketo, Salesforce, and SEO"],
                "missingJobRequirements": ["Analyze market trends and preparing forecasts"],
                "risksOrConcerns": [],
                "limitations": [],
                "signalSummary": "AI summary",
                "suggestedNextAction": "Advance with focused follow-up.",
                "interviewQuestions": [],
                "requirementAssessments": [
                    {
                        "name": "Marketo, Salesforce, and SEO",
                        "normalizedName": "marketo salesforce seo",
                        "category": "tool_or_platform",
                        "importance": "required",
                        "status": "matched",
                        "sourceText": "Proficient with Marketo, Salesforce, and SEO",
                        "evidence": ["Skills listed: Marketo, Salesforce, SEO"],
                        "rationale": "AI rationale",
                    }
                ],
            },
        )

        with (
            patch("app.outposthr.service.bamboohr_jobs", new=AsyncMock(return_value=[sample_job()])),
            patch("app.outposthr.service._read_candidate_cache", return_value=[candidate]),
            patch("app.outposthr.service.bamboohr_candidates_for_job", new=AsyncMock()) as fetch_candidates,
        ):
            _, cached = asyncio.run(
                candidates_for_job_for_settings(
                    "bamboohr-job-42",
                    SimpleNamespace(outposthr_integration_mode="bamboohr"),
                )
            )

        self.assertEqual(cached[0].analysis.overall_score, 88)
        self.assertEqual(
            cached[0].analysis.requirement_assessments[0].evidence,
            ["Skills listed: Marketo, Salesforce, SEO"],
        )
        fetch_candidates.assert_not_called()

    def test_wrapped_bamboohr_payloads_are_normalized_to_lists(self) -> None:
        self.assertEqual(_ensure_list({"jobs": [{"id": 1}, {"id": 2}]}), [{"id": 1}, {"id": 2}])
        self.assertEqual(_ensure_list({"applications": [{"id": 3}]}), [{"id": 3}])

    def test_job_description_uses_bamboohr_payload_text(self) -> None:
        job = _job_from_bamboohr(
            {
                "id": 42,
                "title": {"label": "Backend Engineer"},
                "department": {"label": "Engineering"},
                "location": {"label": "Remote"},
                "status": {"label": "Open"},
                "descriptionHtml": "<p>Build Python services and own PostgreSQL reliability.</p>",
            }
        )

        self.assertEqual(
            job.description,
            "Build Python services and own PostgreSQL reliability.",
        )
        self.assertTrue(
            any("python" in requirement.keywords for requirement in job.requirements)
        )

    def test_resume_download_references_find_attachment_urls(self) -> None:
        references = _resume_download_references(
            {
                "attachments": [
                    {"name": "Avery Resume.pdf", "downloadUrl": "/files/123"},
                    {"name": "Portfolio", "url": "https://example.com"},
                ],
            },
            {"linkedinUrl": "https://linkedin.example/avery"},
        )

        self.assertEqual(references, ["/files/123"])

    def test_resume_text_from_plain_downloaded_bytes(self) -> None:
        text = _resume_text_from_bytes(
            b"Built Python APIs with PostgreSQL and Kafka.",
            "text/plain; charset=utf-8",
        )

        self.assertEqual(text, "Built Python APIs with PostgreSQL and Kafka.")

    def test_resume_text_from_downloaded_docx_bytes(self) -> None:
        document_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Built FastAPI services</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Owned PostgreSQL reliability</w:t></w:r></w:p></w:body>"
            "</w:document>"
        )
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("word/document.xml", document_xml)

        text = _resume_text_from_bytes(
            buffer.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        self.assertEqual(text, "Built FastAPI services\n\nOwned PostgreSQL reliability")

    def test_office_converter_lookup_uses_cli_converter(self) -> None:
        with patch(
            "app.outposthr.service.shutil.which",
            side_effect=lambda executable: "/usr/bin/libreoffice"
            if executable == "libreoffice"
            else None,
        ):
            self.assertEqual(_find_office_converter(), "/usr/bin/libreoffice")

    def test_resume_pdf_preview_pages_render_to_png(self) -> None:
        if not shutil.which("pdftoppm"):
            self.skipTest("pdftoppm is not installed")

        pdf = _text_to_pdf_preview("Built Python APIs with PostgreSQL.", "resume.txt")

        pages = _render_pdf_preview_pages(999999, pdf)

        self.assertEqual(len(pages), 1)
        self.assertTrue(pages[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))


class OutpostHRResumeHookTests(unittest.IsolatedAsyncioTestCase):
    async def test_resume_download_hook_returns_parsed_attachment_text(self) -> None:
        client = BambooHRClient.__new__(BambooHRClient)

        async def get_bytes(reference: str) -> tuple[bytes, str]:
            self.assertEqual(reference, "/files/123")
            return b"Resume text: built Python APIs with PostgreSQL.", "text/plain"

        client.get_bytes = get_bytes

        comparison = await client.resume_text_from_application(
            {"attachments": [{"name": "Resume", "downloadUrl": "/files/123"}]},
            {},
        )

        self.assertEqual(comparison.status, "parsed")
        self.assertEqual(comparison.source, "bamboohr_attachment")
        self.assertIn("Python APIs", comparison.text)


class OutpostHRRouteTests(unittest.TestCase):
    def test_jobs_endpoint_returns_posted_jobs_without_candidates_payload(self) -> None:
        response = TestClient(app).get("/api/v1/outposthr/jobs")

        self.assertEqual(response.status_code, 200)
        jobs = response.json()["data"]
        self.assertTrue(jobs)
        self.assertEqual(jobs[0]["id"], "job-ats-1042")
        self.assertIn("candidateCount", jobs[0])

    def test_workspace_exposes_resume_source_and_confidence(self) -> None:
        response = TestClient(app).get("/api/v1/outposthr/workspace")

        self.assertEqual(response.status_code, 200)
        candidate = response.json()["data"]["candidates"][0]
        self.assertEqual(candidate["resumeParseStatus"], "parsed")
        self.assertEqual(candidate["resumeTextSource"], "demo_resume")
        self.assertEqual(candidate["analysis"]["confidence"], "high")

    def test_candidates_endpoint_returns_rankable_candidate_analysis(self) -> None:
        response = TestClient(app).get("/api/v1/outposthr/jobs/job-ats-1042/candidates")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["job"]["id"], "job-ats-1042")
        self.assertTrue(data["candidates"])
        self.assertTrue(all(candidate["jobId"] == "job-ats-1042" for candidate in data["candidates"]))
        self.assertTrue(all(candidate["analysis"]["missingJobRequirements"] is not None for candidate in data["candidates"]))
        scores = [candidate["analysis"]["overallScore"] for candidate in data["candidates"]]
        self.assertEqual(scores, sorted(scores, reverse=True))


if __name__ == "__main__":
    unittest.main()
