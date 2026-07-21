from __future__ import annotations

import unittest
from unittest.mock import patch

from pydantic_ai.models.test import TestModel

from app.config import get_settings
from app.onboarding.agent import create_resume_agent, parse_resume_with_agent
from app.onboarding.latex import escape_latex, render_profile_draft_latex
from app.onboarding.parser import extract_pdf_text_result, parse_resume_text
from app.onboarding.schemas import ProfileDraft


SAMPLE_RESUME = """
Alex Rivera
alex@example.com | +1 (555) 123-4567 | https://linkedin.com/in/alex

PROFESSIONAL SUMMARY
Backend engineer who builds reliable recruiting systems.

EDUCATION
Example University
Bachelor of Science in Computer Science
2018 - 2022

WORK EXPERIENCE
Software Engineer
Acme Corporation
Jan 2022 - Present
Built Python services for the recruiting platform
Improved API latency by 30 percent

SKILLS
Languages: Python, TypeScript, SQL
Tools: Docker | PostgreSQL; Git

PROJECTS
Candidate Match Dashboard | React, FastAPI
Jan 2023 - Jun 2023
Role: Full-stack developer
* Built a resume-to-job matching dashboard.
Technologies: PostgreSQL, Docker

Portfolio Website
* Designed and shipped a responsive personal portfolio.
Technologies: Next.js; Tailwind CSS
"""

LETTER_SPACED_RESUME = """
S E B A S T I A N  B E N N E T T
+ 1 2 3 - 4 5 6 - 7 8 9 0 h e l l o @ e x a m p l e . c o m
E D U C A T I O N
B a c h e l o r  o f  A c c o u n t i n g
B o r c e l l e  U n i v e r s i t y  |  2 0 1 8 - 2 0 2 2
W O R K  E X P E R I E N C E
S e n i o r  A c c o u n t a n t
S a l f o r d  &  C o .  |  2 0 2 2  -  P r e s e n t
S K I L L S
A u d i t i n g
F i n a n c i a l  R e p o r t i n g
"""

WRAPPED_PROJECTS_RESUME = """
Jannat Shaheer
PROJECTS
AIRYZE - intelligent aqi monitoring
React, Node.js, Express, Online APIs, PostgreSQL
Real-time air quality app with interactive maps, historical data, pollutant
insights, and health-based alerts on Gmail.
Interactive AI Chatbot to answer questions related to air quality using Grok
API
Farm Data Management System
HTML,CSS, Node.js, Express, MySQL
A role-based farm data collection and management system designed to
streamline agricultural record-keeping and analytics.
This system allows administrators and field facilitators to manage farmers,
crops, livestock, land usage, and farming activities efficiently.
Movie Searching Website
HTML, CSS, Node.js, Express, MySQL
Provides users a platform to search for and explore detailed movie info like
release year, genre, rating, and cast. It offers robust search filters, rating
distribution visualizations, and a responsive design for seamless access.
SKILLS
React, Node.js, PostgreSQL
"""


PARSED_RESUME = {
    "summary": "Backend engineer who builds reliable recruiting systems.",
    "contactInfo": {
        "fullName": "Alex Rivera",
        "email": "alex@example.com",
        "phone": "+1 555 123 4567",
        "linkedinUrl": "https://linkedin.com/in/alex",
    },
    "education": [
        {
            "institution": "Example University",
            "degree": "BS Computer Science",
            "startDate": "2018",
            "endDate": "2022",
        }
    ],
    "workExperience": [
        {
            "company": "Acme & Co.",
            "title": "Software Engineer",
            "startDate": "2022",
            "endDate": "Present",
            "highlights": ["Improved API latency by 30%"],
        }
    ],
    "projects": [
        {
            "name": "Candidate Match Dashboard",
            "role": "Full-stack developer",
            "description": "Matched resumes to jobs.",
            "technologies": ["Python", "PostgreSQL"],
        }
    ],
    "skills": ["Python", "PostgreSQL"],
    "additionalSections": [
        {
            "title": "Awards & Certifications",
            "items": ["Winner, R&D Challenge (2025)"],
        }
    ],
    "targetPreferences": {
        "targetRoles": [],
        "preferredLocation": None,
        "minMatchThreshold": 85,
    },
}

ADDITIONAL_SECTIONS_RESUME = """
Alex Rivera
alex@example.com
A W ARDS & CER TIFICA TIONS
Runner Up, Quantum Hackathon - Ranked second overall.
Cloud Engineer Certification - Valid through 2027.
LEADERSHIP & COMMUNITY
Chapter Lead - Mentored 20 students and organized technical workshops.
"""


class ResumeAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_pydantic_validated_profile_draft(self) -> None:
        agent = create_resume_agent(model=TestModel(custom_output_args=PARSED_RESUME))

        draft = await parse_resume_with_agent(
            "Alex Rivera\nSoftware Engineer at Acme & Co.", agent=agent
        )

        self.assertEqual(draft.contact_info.full_name, "Alex Rivera")
        self.assertEqual(
            draft.summary,
            "Backend engineer who builds reliable recruiting systems.",
        )
        self.assertEqual(draft.work_experience[0].company, "Acme & Co.")
        self.assertEqual(draft.projects[0].name, "Candidate Match Dashboard")
        self.assertEqual(draft.skills, ["Python", "PostgreSQL"])

    async def test_rejects_empty_resume_before_calling_model(self) -> None:
        agent = create_resume_agent(model=TestModel(custom_output_args=PARSED_RESUME))

        with self.assertRaisesRegex(ValueError, "readable text"):
            await parse_resume_with_agent(" \n ", agent=agent)


class ResumeAgentProviderTests(unittest.TestCase):
    def test_builds_requested_provider_fallback_order(self) -> None:
        settings = get_settings().model_copy(
            update={
                "gemini_api_key": "gemini-test-key",
                "groq_api_key": "groq-test-key",
                "ollama_model": "llama3:latest",
            }
        )

        agent = create_resume_agent(settings)

        self.assertEqual(
            agent.model.model_name,
            f"fallback:{settings.gemini_model},{settings.groq_model},{settings.ollama_model}",
        )


class ResumeParserTests(unittest.TestCase):
    def test_maps_contact_sections_and_skills_to_draft(self) -> None:
        draft = parse_resume_text(SAMPLE_RESUME)

        self.assertEqual(draft.contact_info.full_name, "Alex Rivera")
        self.assertEqual(str(draft.contact_info.email), "alex@example.com")
        self.assertEqual(
            draft.summary,
            "Backend engineer who builds reliable recruiting systems.",
        )
        self.assertIn("555", draft.contact_info.phone or "")
        self.assertEqual(draft.education[0].institution, "Example University")
        self.assertIn("Bachelor", draft.education[0].degree or "")
        self.assertEqual(draft.work_experience[0].company, "Acme Corporation")
        self.assertEqual(draft.work_experience[0].title, "Software Engineer")
        self.assertEqual(draft.work_experience[0].end_date, "Present")
        self.assertEqual(
            draft.skills, ["Python", "TypeScript", "SQL", "Docker", "PostgreSQL", "Git"]
        )
        self.assertEqual(len(draft.projects), 2)
        self.assertEqual(draft.projects[0].name, "Candidate Match Dashboard")
        self.assertEqual(draft.projects[0].role, "Full-stack developer")
        self.assertEqual(
            draft.projects[0].technologies,
            ["React", "FastAPI", "PostgreSQL", "Docker"],
        )
        self.assertEqual(draft.projects[1].name, "Portfolio Website")
        self.assertEqual(draft.target_preferences.min_match_threshold, 85)

    def test_rejects_empty_resume_text(self) -> None:
        with self.assertRaisesRegex(ValueError, "readable text"):
            parse_resume_text(" \n ")

    def test_normalizes_letter_spaced_pdf_text(self) -> None:
        draft = parse_resume_text(LETTER_SPACED_RESUME)

        self.assertEqual(draft.contact_info.full_name, "SEBASTIAN BENNETT")
        self.assertEqual(str(draft.contact_info.email), "hello@example.com")
        self.assertEqual(draft.education[0].institution, "Borcelle University")
        self.assertEqual(draft.education[0].degree, "Bachelor of Accounting")
        self.assertEqual(draft.work_experience[0].company, "Salford & Co.")
        self.assertEqual(draft.work_experience[0].title, "Senior Accountant")
        self.assertEqual(draft.work_experience[0].end_date, "Present")
        self.assertEqual(draft.skills, ["Auditing", "Financial Reporting"])

    def test_groups_wrapped_project_descriptions_under_their_titles(self) -> None:
        draft = parse_resume_text(WRAPPED_PROJECTS_RESUME)

        self.assertEqual(
            [project.name for project in draft.projects],
            [
                "AIRYZE - intelligent aqi monitoring",
                "Farm Data Management System",
                "Movie Searching Website",
            ],
        )
        self.assertIn("Interactive AI Chatbot", draft.projects[0].description or "")
        self.assertIn("field facilitators", draft.projects[1].description or "")
        self.assertIn("responsive design", draft.projects[2].description or "")
        self.assertEqual(
            draft.projects[0].technologies,
            ["React", "Node.js", "Express", "Online APIs", "PostgreSQL"],
        )

    def test_preserves_awards_and_leadership_as_additional_sections(self) -> None:
        draft = parse_resume_text(ADDITIONAL_SECTIONS_RESUME)

        self.assertEqual(
            [section.title for section in draft.additional_sections],
            ["Awards & Certifications", "Leadership & Community"],
        )
        self.assertIn("Quantum Hackathon", draft.additional_sections[0].items[0])
        self.assertIn("Mentored 20 students", draft.additional_sections[1].items[0])

    @patch("app.onboarding.parser._ocr_text")
    @patch("app.onboarding.parser._pdftotext_text")
    @patch("app.onboarding.parser._pypdf_text")
    def test_uses_ocr_only_when_it_improves_low_quality_native_text(
        self, pypdf_text, pdftotext_text, ocr_text
    ) -> None:
        pypdf_text.return_value = ("x", 1)
        pdftotext_text.return_value = ""
        ocr_text.return_value = SAMPLE_RESUME

        result = extract_pdf_text_result(b"%PDF-test")

        self.assertEqual(result.method, "tesseract-ocr")
        self.assertGreater(result.quality, 0.72)


class LatexResumeTests(unittest.TestCase):
    def test_renders_standalone_latex_and_escapes_resume_text(self) -> None:
        draft = ProfileDraft.model_validate(PARSED_RESUME)

        latex = render_profile_draft_latex(draft)

        self.assertTrue(latex.startswith(r"\documentclass"))
        self.assertIn(r"\begin{document}", latex)
        self.assertIn(r"Acme \& Co.", latex)
        self.assertIn(r"30\%", latex)
        self.assertIn(r"\section*{Projects}", latex)
        self.assertIn(r"\section*{Awards \& Certifications}", latex)
        self.assertIn(r"Winner, R\&D Challenge (2025)", latex)
        self.assertTrue(latex.rstrip().endswith(r"\end{document}"))

    def test_escapes_all_latex_control_characters(self) -> None:
        escaped = escape_latex("A&B_#1% ${x} ~ ^ \\")

        for expected in (
            r"\&",
            r"\_",
            r"\#",
            r"\%",
            r"\$",
            r"\{",
            r"\}",
            r"\textasciitilde{}",
            r"\textasciicircum{}",
            r"\textbackslash{}",
        ):
            self.assertIn(expected, escaped)


if __name__ == "__main__":
    unittest.main()
