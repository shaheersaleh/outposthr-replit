from __future__ import annotations

import unittest

from app.models import ProfileFactCreate
from app.onboarding.router import _fact_rows
from app.onboarding.schemas import ProfileDraft


class ResumeFactRowsTests(unittest.TestCase):
    def test_finalized_resume_rows_follow_profile_fact_validation(self) -> None:
        draft = ProfileDraft.model_validate(
            {
                "contactInfo": {
                    "fullName": "Alex Rivera",
                    "email": "alex@example.com",
                    "linkedinUrl": "https://linkedin.com/in/alex",
                },
                "education": [
                    {
                        "institution": "Example University",
                        "degree": "BS Computer Science",
                    }
                ],
                "workExperience": [
                    {
                        "company": "Acme",
                        "title": "Engineer",
                        "highlights": ["Built recruiting services"],
                    }
                ],
                "skills": ["Python"],
            }
        )

        rows = _fact_rows(draft, "resume-upload:test")

        self.assertEqual(
            [row[1] for row in rows[:3]],
            ["Full name", "Email", "LinkedIn"],
        )
        for fact_type, label, value, source_reference, sort_order in rows:
            ProfileFactCreate.model_validate(
                {
                    "factType": fact_type,
                    "label": label,
                    "value": value,
                    "source": "resume",
                    "sourceReference": source_reference,
                    "isVerified": True,
                    "sortOrder": sort_order,
                }
            )


if __name__ == "__main__":
    unittest.main()
