from __future__ import annotations

import unittest

from pydantic import ValidationError

from app.models import ProfileFactCreate, ProfileFactUpdate


class ProfileFactValidationTests(unittest.TestCase):
    def test_accepts_every_supported_verified_fact_type(self) -> None:
        facts = [
            {"factType": "personal", "label": "LinkedIn", "value": "linkedin.com/in/alex"},
            {
                "factType": "education",
                "label": "NUST",
                "value": {"institution": "NUST", "degree": "BS Computer Science"},
            },
            {
                "factType": "work_experience",
                "label": "Engineer at Outpost",
                "value": {"company": "Outpost", "title": "Engineer", "current": True},
            },
            {
                "factType": "project",
                "label": "Outpost",
                "value": {"name": "Outpost", "description": "Career intelligence"},
            },
            {"factType": "skill", "label": "FastAPI", "value": "FastAPI"},
            {
                "factType": "target_preference",
                "label": "Search preferences",
                "value": {
                    "keywords": ["Backend Engineer"],
                    "locations": ["Remote"],
                    "minimumMatchThreshold": 80,
                },
            },
        ]

        validated = [ProfileFactCreate.model_validate(fact) for fact in facts]

        self.assertTrue(all(fact.is_verified for fact in validated))

    def test_rejects_unverified_facts(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Only verified profile facts"):
            ProfileFactCreate.model_validate(
                {
                    "factType": "skill",
                    "label": "FastAPI",
                    "value": "FastAPI",
                    "isVerified": False,
                }
            )

    def test_requires_evidence_reference_for_non_manual_sources(self) -> None:
        with self.assertRaisesRegex(ValidationError, "sourceReference is required"):
            ProfileFactCreate.model_validate(
                {
                    "factType": "skill",
                    "label": "FastAPI",
                    "value": "FastAPI",
                    "source": "resume",
                }
            )

    def test_rejects_free_text_for_structured_entry_types(self) -> None:
        for fact_type in ("education", "work_experience", "project"):
            with self.subTest(fact_type=fact_type):
                with self.assertRaises(ValidationError):
                    ProfileFactCreate.model_validate(
                        {"factType": fact_type, "label": "Claim", "value": "unstructured claim"}
                    )

    def test_rejects_invalid_target_threshold(self) -> None:
        with self.assertRaisesRegex(ValidationError, "between 50 and 100"):
            ProfileFactCreate.model_validate(
                {
                    "factType": "target_preference",
                    "label": "Search preferences",
                    "value": {"minimumMatchThreshold": 101},
                }
            )
        with self.assertRaisesRegex(ValidationError, "between 50 and 100"):
            ProfileFactCreate.model_validate(
                {
                    "factType": "target_preference",
                    "label": "Search preferences",
                    "value": {"minimumMatchThreshold": 49},
                }
            )

    def test_update_cannot_mark_fact_unverified(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Only verified profile facts"):
            ProfileFactUpdate.model_validate({"isVerified": False})


if __name__ == "__main__":
    unittest.main()
