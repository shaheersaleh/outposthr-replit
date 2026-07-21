from __future__ import annotations

import unittest

from pydantic_ai.models.test import TestModel

from app.fit_scoring.agent import assess_fit, create_fit_scoring_agent
from app.fit_scoring.schemas import FitAssessment, FitRoute, final_score, route_for_score
from app.fit_scoring.service import content_hash, local_fit_assessment, resume_snapshot
from app.resume_schemas import ResumeDraft


ASSESSMENT = {
    "skillsScore": 80,
    "experienceScore": 70,
    "roleAlignmentScore": 90,
    "educationScore": 100,
    "matchedSkills": [
        {"skill": "Python", "evidence": ["Built Python APIs at Acme"]}
    ],
    "missingSkills": [
        {
            "skill": "Kubernetes",
            "importance": "preferred",
            "rationale": "The job prefers Kubernetes and the resume does not mention it.",
            "userFriendlyReason": "Kubernetes matters because infrastructure-heavy backend roles expect deployment awareness.",
            "recommendedAction": "Add a small container orchestration example or deployment note that names Kubernetes.",
            "evidenceGapType": "missing_project",
            "learningPriority": "near_term",
        }
    ],
    "evidence": ["Built backend services with FastAPI and PostgreSQL."],
    "rationale": "Strong backend alignment with one preferred infrastructure gap.",
}


def sample_resume() -> ResumeDraft:
    return ResumeDraft.model_validate(
        {
            "headline": "Backend Engineer",
            "summary": "Builds reliable APIs.",
            "contact": {
                "email": "private@example.com",
                "phone": "+1 555 0100",
                "linkedin": "https://linkedin.com/in/private",
            },
            "visibility": {},
            "skills": ["Python", "FastAPI", "PostgreSQL"],
            "experiences": [
                {
                    "id": "experience-1",
                    "company": "Acme",
                    "title": "Software Engineer",
                    "description": "Built Python APIs at Acme.",
                    "highlights": ["Reduced API latency by 30%."],
                }
            ],
            "projects": [],
            "education": [],
            "additionalSections": [],
        }
    )


class FitScoringTests(unittest.TestCase):
    def test_backend_computes_weighted_score_and_route(self) -> None:
        assessment = FitAssessment.model_validate(ASSESSMENT)

        score = final_score(assessment)

        self.assertEqual(score, 80.0)
        self.assertEqual(
            route_for_score(score, strong_threshold=75, tailor_threshold=50),
            FitRoute.strong_match,
        )
        self.assertEqual(
            route_for_score(62, strong_threshold=75, tailor_threshold=50),
            FitRoute.tailoring_recommended,
        )
        self.assertEqual(
            route_for_score(49, strong_threshold=75, tailor_threshold=50),
            FitRoute.sub_threshold,
        )

    def test_resume_snapshot_excludes_contact_data(self) -> None:
        snapshot = resume_snapshot(sample_resume())
        serialized = str(snapshot)

        self.assertNotIn("contact", snapshot)
        self.assertNotIn("private@example.com", serialized)
        self.assertNotIn("555 0100", serialized)
        self.assertNotIn("linkedin.com/in/private", serialized)
        self.assertIn("Python", snapshot["skills"])

    def test_content_hash_is_stable_and_changes_with_content(self) -> None:
        first = {"title": "Engineer", "description": "Build APIs"}
        same_different_order = {"description": "Build APIs", "title": "Engineer"}
        changed = {"title": "Engineer", "description": "Build data pipelines"}

        self.assertEqual(content_hash(first), content_hash(same_different_order))
        self.assertNotEqual(content_hash(first), content_hash(changed))

    def test_local_fit_assessment_returns_valid_score_when_provider_fails(self) -> None:
        assessment = local_fit_assessment(
            {"title": "Backend Engineer", "description": "Build Python and FastAPI services."},
            resume_snapshot(sample_resume()),
            error=RuntimeError("provider timeout"),
        )

        self.assertGreater(final_score(assessment), 0)
        self.assertEqual(assessment.matched_skills[0].skill, "Python")
        self.assertIn("fallback", assessment.rationale)


class FitScoringAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_returns_validated_structured_assessment(self) -> None:
        agent = create_fit_scoring_agent(
            model=TestModel(custom_output_args=ASSESSMENT)
        )

        assessment = await assess_fit(
            {"title": "Backend Engineer", "description": "Python APIs"},
            resume_snapshot(sample_resume()),
            agent=agent,
        )

        self.assertEqual(assessment.skills_score, 80)
        self.assertEqual(assessment.matched_skills[0].skill, "Python")
        self.assertEqual(assessment.missing_skills[0].importance, "preferred")
        self.assertEqual(
            assessment.missing_skills[0].recommended_action,
            "Add a small container orchestration example or deployment note that names Kubernetes.",
        )


if __name__ == "__main__":
    unittest.main()
