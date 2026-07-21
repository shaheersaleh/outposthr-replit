from __future__ import annotations

import unittest

from app.onboarding.router import _fact_rows
from app.onboarding.schemas import ProfileDraft
from app.resume_documents import (
    TailoringSessionUpdate,
    deactivate_resume_document,
    list_resume_documents,
    profile_draft_to_resume_draft,
)
from app.resume_pdf import render_resume_latex


class _Cursor:
    def __init__(self, row=None, rows=None) -> None:
        self.row = row
        self.rows = rows or []

    async def fetchone(self):
        return self.row

    async def fetchall(self):
        return self.rows


class _RecordingConnection:
    def __init__(self) -> None:
        self.calls = []

    async def execute(self, query, parameters):
        self.calls.append((" ".join(query.split()), parameters))
        return _Cursor({"id": parameters[0]})


class _ResumeListConnection:
    def __init__(self, rows) -> None:
        self.rows = rows
        self.calls = []

    async def execute(self, query, parameters):
        self.calls.append((" ".join(query.split()), parameters))
        if query.lstrip().upper().startswith("SELECT"):
            return _Cursor(rows=self.rows)
        return _Cursor()


class ResumeDocumentConversionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = ProfileDraft.model_validate(
            {
                "summary": "Backend engineer focused on reliable services.",
                "contactInfo": {
                    "fullName": "Alex Rivera",
                    "email": "alex@example.com",
                    "phone": "+1 555 0100",
                    "linkedinUrl": "https://linkedin.com/in/alex",
                },
                "workExperience": [
                    {
                        "company": "Acme",
                        "title": "Software Engineer",
                        "startDate": "2022",
                        "endDate": "Present",
                        "highlights": ["Built reliable APIs"],
                    }
                ],
                "projects": [
                    {
                        "name": "Outpost",
                        "description": "Resume workspace.",
                        "technologies": ["FastAPI", "Next.js"],
                    }
                ],
                "education": [
                    {
                        "institution": "NUST",
                        "degree": "BS",
                        "fieldOfStudy": "Computer Science",
                    }
                ],
                "skills": ["Python", "PostgreSQL"],
                "additionalSections": [
                    {
                        "title": "Awards & Certifications",
                        "items": ["Runner Up - Quantum Hackathon"],
                    }
                ],
                "targetPreferences": {
                    "targetRoles": ["Backend Engineer"],
                    "preferredLocation": "Remote",
                    "minMatchThreshold": 85,
                },
            }
        )

    def test_maps_reviewed_pdf_data_to_editable_resume(self) -> None:
        draft = profile_draft_to_resume_draft(
            self.profile,
            account_email="account@example.com",
            source_reference="resume-upload:abc",
        )

        self.assertEqual(draft.headline, "Backend Engineer")
        self.assertEqual(draft.summary, self.profile.summary)
        self.assertEqual(draft.contact.email, "alex@example.com")
        self.assertEqual(draft.experiences[0].dates, "2022 - Present")
        self.assertIn("Technologies: FastAPI, Next.js", draft.projects[0].description)
        self.assertEqual(draft.education[0].degree, "BS - Computer Science")
        self.assertTrue(draft.experiences[0].id.startswith("resume-upload:abc"))
        self.assertEqual(draft.additional_sections[0].title, "Awards & Certifications")
        self.assertIn("Quantum Hackathon", draft.additional_sections[0].items[0])

    def test_resume_fact_rows_accept_project_technologies_and_preferences(self) -> None:
        rows = _fact_rows(self.profile, "resume-upload:abc")

        project = next(row for row in rows if row[0] == "project")
        preference = next(row for row in rows if row[0] == "target_preference")
        self.assertEqual(project[2]["technologies"], ["FastAPI", "Next.js"])
        self.assertEqual(preference[2]["keywords"], ["Backend Engineer"])
        self.assertEqual(preference[2]["locations"], ["Remote"])

    def test_tailoring_session_accepts_exact_latex_source(self) -> None:
        draft = profile_draft_to_resume_draft(
            self.profile,
            account_email="account@example.com",
            source_reference="resume-upload:abc",
        )
        source = "\\documentclass{article}\\begin{document}Edited\\end{document}"

        update = TailoringSessionUpdate.model_validate(
            {"draft": draft.model_dump(by_alias=True), "latexSource": source}
        )

        self.assertEqual(update.latex_source, source)

    def test_tailoring_session_accepts_chat_context(self) -> None:
        draft = profile_draft_to_resume_draft(
            self.profile,
            account_email="account@example.com",
            source_reference="resume-upload:abc",
        )

        update = TailoringSessionUpdate.model_validate(
            {
                "draft": draft.model_dump(by_alias=True),
                "chatMessages": [
                    {"role": "user", "text": "Move education on top.", "changed": []},
                    {
                        "role": "assistant",
                        "text": "I moved Education above Experience.",
                        "changed": ["Layout"],
                    },
                ],
                "chatSummary": "User asked to move Education above Experience.",
            }
        )

        self.assertEqual(len(update.chat_messages), 2)
        self.assertIn("Education", update.chat_summary)


class ResumeDocumentListingTests(unittest.IsolatedAsyncioTestCase):
    async def test_listing_preserves_custom_saved_latex_source(self) -> None:
        draft = profile_draft_to_resume_draft(
            ProfileDraft.model_validate(
                {
                    "summary": "Backend engineer.",
                    "contactInfo": {"email": "alex@example.com"},
                    "workExperience": [],
                    "projects": [],
                    "education": [],
                    "skills": ["Python"],
                    "targetPreferences": {"targetRoles": ["Backend Engineer"]},
                }
            ),
            account_email="account@example.com",
            source_reference="resume-upload:abc",
        )
        custom_source = "\\documentclass{article}\\begin{document}Custom\\end{document}"
        connection = _ResumeListConnection(
            [
                {
                    "id": "resume-id",
                    "fullName": "Alex Example",
                    "draft": draft.model_dump(mode="json", by_alias=True),
                    "latexSource": custom_source,
                }
            ]
        )

        documents = await list_resume_documents(connection, "user-id")

        self.assertEqual(documents[0]["latexSource"], custom_source)
        self.assertEqual(len(connection.calls), 1)

    async def test_listing_regenerates_only_legacy_placeholder_latex(self) -> None:
        draft = profile_draft_to_resume_draft(
            ProfileDraft.model_validate(
                {
                    "summary": "Backend engineer.",
                    "contactInfo": {"email": "alex@example.com"},
                    "workExperience": [],
                    "projects": [],
                    "education": [],
                    "skills": ["Python"],
                    "targetPreferences": {"targetRoles": ["Backend Engineer"]},
                }
            ),
            account_email="account@example.com",
            source_reference="resume-upload:abc",
        )
        connection = _ResumeListConnection(
            [
                {
                    "id": "resume-id",
                    "fullName": "Alex Example",
                    "draft": draft.model_dump(mode="json", by_alias=True),
                    "latexSource": "% OUTPOST_LEGACY_REGENERATE",
                }
            ]
        )

        documents = await list_resume_documents(connection, "user-id")

        self.assertEqual(documents[0]["latexSource"], render_resume_latex("Alex Example", draft))
        self.assertEqual(len(connection.calls), 2)
        self.assertIn("UPDATE resume_documents SET latex_source", connection.calls[1][0])


class ResumeDocumentRemovalTests(unittest.IsolatedAsyncioTestCase):
    async def test_removal_deactivates_resume_and_closes_live_references(self) -> None:
        connection = _RecordingConnection()

        await deactivate_resume_document(
            connection,
            user_id="user-id",
            resume_id="resume-id",
        )

        self.assertEqual(len(connection.calls), 3)
        self.assertIn("SET is_active = false", connection.calls[0][0])
        self.assertIn("SET status = 'discarded'", connection.calls[1][0])
        self.assertIn("SET selected = false", connection.calls[2][0])


if __name__ == "__main__":
    unittest.main()
