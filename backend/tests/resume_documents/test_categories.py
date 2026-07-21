from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.resume_categories import (
    CategoryClassification,
    _parse_classification,
    classify_category,
    heuristic_category,
    normalize_category_key,
    score_resume_for_job,
)
from app.resume_schemas import ResumeDraft


def draft(headline: str, summary: str, skills: list[str]) -> ResumeDraft:
    return ResumeDraft.model_validate(
        {
            "headline": headline,
            "summary": summary,
            "contact": {"email": "candidate@example.com"},
            "visibility": {},
            "skills": skills,
            "experiences": [],
            "projects": [],
            "education": [],
        }
    )


class ResumeCategoryTests(unittest.TestCase):
    def test_seniority_does_not_create_a_different_software_category(self) -> None:
        variants = (
            "Associate Software Engineering",
            "Senior Software Engineer",
            "Staff Software Engineer",
            "Software Development",
        )

        self.assertEqual(
            {normalize_category_key(value) for value in variants},
            {"software_engineering"},
        )

    def test_design_categories_remain_distinct(self) -> None:
        self.assertEqual(
            heuristic_category("Brand and graphic designer using Illustrator").category_key,
            "graphic_design",
        )
        self.assertEqual(
            heuristic_category("Senior UX designer focused on user experience").category_key,
            "ux_ui_design",
        )

    def test_unknown_provider_label_is_safely_downgraded_to_general(self) -> None:
        result = _parse_classification(
            '{"categoryKey":"Wizardry","confidence":0.99}', "gemini"
        )

        self.assertEqual(result.category_key, "general")
        self.assertLessEqual(result.confidence, 0.4)

    def test_provider_fallback_order_is_gemini_then_groq(self) -> None:
        settings = SimpleNamespace(
            gemini_api_key="gemini-key",
            gemini_model="gemini-model",
            groq_api_key="groq-key",
            groq_model="groq-model",
            ollama_model=None,
            ollama_base_url="http://127.0.0.1:11434",
            category_classification_timeout_seconds=3,
        )
        expected = CategoryClassification(
            "software_engineering", "Software Engineering", 0.91, "groq"
        )
        with (
            patch("app.resume_categories.get_settings", return_value=settings),
            patch(
                "app.resume_categories._gemini_category",
                side_effect=RuntimeError("unavailable"),
            ) as gemini,
            patch("app.resume_categories._groq_category", return_value=expected) as groq,
        ):
            result = classify_category("Backend software engineer", "test-request")

        self.assertEqual(result, expected)
        gemini.assert_called_once()
        groq.assert_called_once()

    def test_job_selection_favors_the_matching_category_resume(self) -> None:
        software = score_resume_for_job(
            draft(
                "Software Engineer",
                "Builds reliable backend APIs and distributed systems.",
                ["Python", "FastAPI", "PostgreSQL"],
            ),
            "software_engineering",
            job_title="Associate Software Engineer",
            job_description="Build Python APIs with FastAPI and PostgreSQL.",
            job_category="software_engineering",
        )
        graphic = score_resume_for_job(
            draft(
                "Graphic Designer",
                "Creates visual identities and brand campaigns.",
                ["Illustrator", "Photoshop", "Typography"],
            ),
            "graphic_design",
            job_title="Associate Software Engineer",
            job_description="Build Python APIs with FastAPI and PostgreSQL.",
            job_category="software_engineering",
        )

        self.assertGreater(software.similarity_score, graphic.similarity_score)
        self.assertEqual(software.category_score, 100)
        self.assertEqual(graphic.category_score, 0)


if __name__ == "__main__":
    unittest.main()
