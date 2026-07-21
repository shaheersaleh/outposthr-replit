from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from app.errors import AppError
from app.routers.resumes import build_local_auto_tailoring, generate_auto_tailoring
from app.routers.resume_tailoring import ResumeTailoringRequest


def request_payload() -> dict:
    return {
        "instruction": "Automatically tailor this resume to the target job.",
        "fullName": "Alex Example",
        "draft": {
            "headline": "Backend Engineer",
            "summary": "Backend engineer focused on reliable Python services.",
            "contact": {
                "email": "alex@example.com",
                "phone": "",
                "linkedin": "",
                "location": "",
                "website": "",
                "showPhone": True,
                "showLinkedin": True,
            },
            "visibility": {
                "summary": True,
                "experience": True,
                "projects": True,
                "education": True,
                "skills": True,
            },
            "skills": ["Python", "FastAPI"],
            "experiences": [],
            "projects": [],
            "education": [],
        },
        "documentSource": "\\documentclass{article}\\begin{document}Resume\\end{document}",
        "job": {
            "title": "Backend Engineer",
            "company": "Outpost",
            "description": "Build reliable APIs.",
            "matches": ["Python"],
            "missing": "",
        },
        "messages": [],
    }


class AutoTailoringTests(unittest.TestCase):
    def test_generate_auto_tailoring_times_out(self) -> None:
        async def slow_to_thread(*_args, **_kwargs):
            await asyncio.sleep(1)

        body = ResumeTailoringRequest.model_validate(request_payload())

        with (
            patch("app.routers.resumes.AUTO_TAILOR_TIMEOUT_SECONDS", 0.01),
            patch("app.routers.resumes.asyncio.to_thread", side_effect=slow_to_thread),
        ):
            with self.assertRaises(AppError) as caught:
                asyncio.run(generate_auto_tailoring(body, "request-timeout"))

        self.assertEqual(caught.exception.status_code, 504)
        self.assertEqual(caught.exception.code, "resume_auto_tailor_timeout")

    def test_local_auto_tailoring_returns_usable_job_specific_draft(self) -> None:
        payload = request_payload()
        draft = ResumeTailoringRequest.model_validate(payload).draft

        result = build_local_auto_tailoring(
            full_name="Alex Example",
            draft=draft,
            job={
                "title": "Senior Backend Engineer",
                "company_name": "Outpost",
                "description": "Build Python and FastAPI services.",
            },
        )

        self.assertEqual(result.draft.headline, "Backend Engineer")
        self.assertEqual(result.draft.skills[:2], ["Python", "FastAPI"])
        self.assertIn("Senior Backend Engineer", result.draft.summary)
        self.assertNotIn("Headline", result.changed)
        self.assertIn("\\begin{document}", result.latex_source)
        self.assertTrue(result.changed)


if __name__ == "__main__":
    unittest.main()
