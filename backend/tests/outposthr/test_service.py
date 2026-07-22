from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import importlib.util
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.outposthr.schemas import BambooHRJob, CandidateApplication, CandidateSignal, JobRequirement
from app.outposthr.service import (
    BambooHRClient,
    _candidate_from_bamboohr,
    _ensure_list,
    _find_office_converter,
    _job_from_bamboohr,
    _render_pdf_preview_pages,
    _resume_download_references,
    _resume_text_from_bytes,
    _text_to_pdf_preview,
    score_candidate,
)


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
        self.assertTrue(
            any(
                assessment.status in {"matched", "partial"}
                and any("Python APIs" in evidence for evidence in assessment.evidence)
                for assessment in scored.analysis.requirement_assessments
            )
        )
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
        if not importlib.util.find_spec("pypdfium2"):
            self.skipTest("pypdfium2 is not installed")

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
