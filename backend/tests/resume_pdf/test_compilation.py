from __future__ import annotations

import asyncio
import json
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.resume_pdf import (
    PdfCompilationFailed,
    ResumeTooLong,
    compact_resume_latex_source,
    compile_latex_pdf,
    compile_one_page_resume_pdf,
    compile_resume_latex_with_fallback,
    compile_reportlab_pdf,
    expand_resume_latex_source,
    latex_escape,
    latex_allows_multiple_pages,
    normalize_resume_latex_source,
    optimize_resume_skills_wrapping,
    render_resume_html,
    render_resume_latex,
    validate_resume_for_ats,
)
from app.routers.resume_tailoring import ResumeDraft, ResumePdfRequest, compile_resume_pdf


def sample_draft() -> ResumeDraft:
    return ResumeDraft.model_validate(
        {
            "headline": "Backend Engineer",
            "summary": "Builds reliable APIs & internal tools.",
            "contact": {
                "email": "alex@example.com",
                "phone": "+1 555 0100",
                "linkedin": "linkedin.com/in/alex",
                "location": "Islamabad",
                "website": "alex.dev",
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
            "experiences": [
                {
                    "id": "experience-1",
                    "company": "Example & Co",
                    "title": "Software Engineer",
                    "dates": "2024 - Present",
                    "location": "Remote",
                    "description": "Developed APIs for customer workflows.",
                    "highlights": ["Reduced latency by 30%"],
                }
            ],
            "projects": [
                {
                    "id": "project-1",
                    "name": "Outpost",
                    "role": "Creator",
                    "dates": "2025",
                    "description": "Resume tailoring assistant.",
                    "url": "",
                }
            ],
            "education": [
                {
                    "id": "education-1",
                    "institution": "NUST",
                    "degree": "BS Computer Science",
                    "dates": "2021 - 2025",
                    "location": "Islamabad",
                    "description": "",
                }
            ],
            "additionalSections": [
                {
                    "id": "additional-1",
                    "title": "Awards & Certifications",
                    "items": ["Runner Up - Quantum Hackathon"],
                }
            ],
        }
    )


class ResumePdfTests(unittest.TestCase):
    def test_escapes_latex_and_normalizes_unicode_dashes(self) -> None:
        self.assertEqual(
            latex_escape(r"R&D_100% — C:\resume"),
            r"R\&D\_100\% - C:\textbackslash{}resume",
        )

    def test_renders_validated_draft_as_polished_latex(self) -> None:
        source = render_resume_latex("Alex & Jordan", sample_draft())

        self.assertIn(r"\documentclass[10pt,a4paper]{article}", source)
        self.assertIn(r"Alex \& Jordan", source)
        self.assertIn(r"\section*{Experience}", source)
        self.assertIn(r"Example \& Co", source)
        self.assertIn(r"\section*{Skills}", source)
        self.assertIn(r"{\raggedright\emergencystretch=2em\relax", source)
        self.assertIn(r"\,\textbullet\,\allowbreak{}", source)
        self.assertIn(r"\section*{Awards \& Certifications}", source)
        self.assertIn("Runner Up - Quantum Hackathon", source)
        self.assertTrue(source.endswith(r"\end{document}"))

    def test_renders_more_compact_resume_layout(self) -> None:
        source = render_resume_latex("Alex", sample_draft(), compact_level=2)

        self.assertIn(r"\usepackage[a4paper,margin=0.36in]{geometry}", source)
        self.assertIn(r"\fontsize{8.5}{9.5}\selectfont", source)
        self.assertIn(r"\titlespacing*{\section}{0pt}{3pt}{1.5pt}", source)

    def test_fit_repair_can_loosen_spacing_without_rewriting_margins(self) -> None:
        emergency_source = render_resume_latex("Alex", sample_draft(), compact_level=3)

        balanced_source = compact_resume_latex_source(emergency_source)

        self.assertIn(r"\usepackage[a4paper,margin=0.28in]{geometry}", balanced_source)
        self.assertIn(r"\fontsize{9.2}{10.8}\selectfont", balanced_source)
        self.assertIn(r"\titlespacing*{\section}{0pt}{6pt}{3pt}", balanced_source)
        self.assertNotIn(r"\fontsize{8.0}{8.8}\selectfont", balanced_source)

    def test_compaction_preserves_explicit_geometry_edges(self) -> None:
        source = "\n".join(
            [
                r"\documentclass[10pt,a4paper]{article}",
                r"\usepackage[a4paper,left=0.65in,right=0.7in,top=0.55in,bottom=0.6in]{geometry}",
                r"\usepackage{titlesec}",
                r"\titlespacing*{\section}{0pt}{6pt}{3pt}",
                r"\begin{document}",
                r"\section*{Experience}",
                "Built things.",
                r"\end{document}",
            ]
        )

        compacted = compact_resume_latex_source(source, compact_level=3)

        self.assertIn("left=0.65in", compacted)
        self.assertIn("right=0.7in", compacted)
        self.assertIn("top=0.55in", compacted)
        self.assertIn("bottom=0.6in", compacted)
        self.assertNotIn("margin=0.28in", compacted)
        self.assertIn(r"\titlespacing*{\section}{0pt}{2pt}{1pt}", compacted)

    def test_underfill_repair_expands_typography_and_vertical_spacing(self) -> None:
        source = render_resume_latex("Alex", sample_draft())

        expanded = expand_resume_latex_source(source, 3)

        self.assertIn(r"\fontsize{10}{12}\selectfont", expanded)
        self.assertIn(r"\titlespacing*{\section}{0pt}{10pt}{4.5pt}", expanded)
        self.assertIn("itemsep=2.5pt", expanded)

    def test_skills_wrapping_uses_narrow_valid_latex_separators(self) -> None:
        source = render_resume_latex("Alex", sample_draft()).replace(
            r"\,\textbullet\,",
            r" \enspace\textbullet\enspace ",
        )

        optimized = optimize_resume_skills_wrapping(source)
        skills_source = optimized.split(r"\section*{Skills}", 1)[1]

        self.assertIn(r"{\raggedright\emergencystretch=2em\relax", skills_source)
        self.assertIn(r"\,\textbullet\,\allowbreak{}", skills_source)
        self.assertNotIn(r"\enspace\textbullet\enspace", skills_source)
        self.assertNotIn("\t", skills_source)

    def test_normalizes_custom_latex_with_section_rules(self) -> None:
        source = "\n".join(
            [
                r"\documentclass{article}",
                r"\begin{document}",
                r"\section*{Education}",
                "NUST",
                r"\end{document}",
            ]
        )

        normalized = normalize_resume_latex_source(source)

        self.assertIn(r"\usepackage{titlesec}", normalized)
        self.assertIn(r"\titleformat{\section}", normalized)
        self.assertIn(r"\titlerule", normalized)
        self.assertLess(
            normalized.index(r"\titleformat{\section}"),
            normalized.index(r"\begin{document}"),
        )

    def test_normalizes_letter_sources_to_a4_geometry(self) -> None:
        source = "\n".join(
            [
                r"\documentclass[10pt,letterpaper]{article}",
                r"\usepackage[letterpaper,margin=0.5in]{geometry}",
                r"\begin{document}",
                r"\section*{Experience}",
                "Built things",
                r"\end{document}",
            ]
        )

        normalized = normalize_resume_latex_source(source)

        self.assertIn(r"\documentclass[10pt,a4paper]{article}", normalized)
        self.assertIn(r"\usepackage[a4paper,margin=0.5in]{geometry}", normalized)
        self.assertNotIn("letterpaper", normalized)

    def test_normalizes_nested_titlerule_optional_width(self) -> None:
        source = "\n".join(
            [
                r"\documentclass[10pt,a4paper]{article}",
                r"\usepackage{titlesec}",
                r"\titleformat{\section}{\large\bfseries}{}{0pt}{}[\titlerule[0.6pt]]",
                r"\begin{document}",
                r"\section*{Experience}",
                "Built things",
                r"\end{document}",
            ]
        )

        normalized = normalize_resume_latex_source(source)

        self.assertIn(r"[\titlerule]", normalized)
        self.assertNotIn(r"\titlerule[0.6pt]", normalized)

    def test_recovers_fenced_and_json_escaped_latex_source(self) -> None:
        source = (
            "```latex\n"
            r"\\documentclass[10pt,letterpaper]{article}\n"
            r"\\begin{document}\n"
            r"\\section*{Experience}\n"
            r"Built things\n"
            r"\\end{document}"
            "\n```"
        )

        normalized = normalize_resume_latex_source(source)

        self.assertTrue(normalized.startswith(r"\documentclass[10pt,a4paper]{article}"))
        self.assertIn("\n\\begin{document}\n", normalized)
        self.assertNotIn("```", normalized)
        self.assertNotIn(r"\n\begin{document}", normalized)

    def test_recovers_json_wrapped_latex_source_without_splitting_commands(self) -> None:
        source = json.dumps(
            {
                "latexSource": (
                    r"\\documentclass[10pt,letterpaper]{article}\\n"
                    r"\\begin{document}\\n"
                    r"\\normalsize Ready\\n"
                    r"\\end{document}"
                )
            }
        )

        normalized = normalize_resume_latex_source(source)

        self.assertTrue(normalized.startswith(r"\documentclass[10pt,a4paper]{article}"))
        self.assertIn("\n\\begin{document}\n", normalized)
        self.assertIn("\n\\normalsize Ready\n", normalized)
        self.assertNotIn("\n" + "ormalsize Ready", normalized)

    def test_recovers_mixed_literal_newlines_before_braces_and_text(self) -> None:
        source = "\n".join(
            [
                r"\documentclass[10pt,letterpaper]{article}",
                r"\begin{document}",
                r"\normalsize",
                r"\begin{center}\n{\LARGE Candidate}\par",
                r"\section*{Profile}\nBuilt reliable systems.",
                r"\end{center}",
                r"\end{document}",
            ]
        )

        normalized = normalize_resume_latex_source(source)

        self.assertIn("\n\\normalsize\n", normalized)
        self.assertIn("\n\\begin{center}\n{\\LARGE Candidate}\\par\n", normalized)
        self.assertIn("\nBuilt reliable systems.\n", normalized)
        self.assertNotIn(r"\n{", normalized)
        self.assertNotIn(r"\nBuilt", normalized)

    @patch(
        "app.resume_pdf.compile_one_page_resume_pdf",
        side_effect=[PdfCompilationFailed("bad custom source"), b"%PDF-rebuilt"],
    )
    def test_rebuilds_invalid_custom_source_from_validated_draft(
        self, compile_pdf
    ) -> None:
        pdf, recovered = compile_resume_latex_with_fallback(
            r"\documentclass{article}\undefinedcommand\begin{document}\end{document}",
            r"\documentclass{article}\begin{document}Recovered\end{document}",
            compiler="tectonic",
            timeout=20,
        )

        self.assertEqual(pdf, b"%PDF-rebuilt")
        self.assertTrue(recovered)
        self.assertEqual(compile_pdf.call_count, 2)

    @patch("app.routers.resume_tailoring.compile_reportlab_pdf", return_value=b"%PDF-reportlab")
    @patch(
        "app.routers.resume_tailoring.compile_resume_latex_with_fallback",
        side_effect=PdfCompilationFailed("bad fallback source"),
    )
    @patch("app.routers.resume_tailoring.get_settings")
    def test_pdf_route_rebuilds_from_draft_if_latex_recovery_fails(
        self, get_settings, compile_latex, compile_reportlab
    ) -> None:
        get_settings.return_value = SimpleNamespace(
            pdf_renderer="latex",
            latex_compiler="tectonic",
            latex_compile_timeout_seconds=20,
        )
        body = ResumePdfRequest.model_validate(
            {
                "fullName": "Alex Example",
                "draft": sample_draft().model_dump(mode="json", by_alias=True),
                "latexSource": r"\documentclass{article}\undefinedcommand",
            }
        )
        request = SimpleNamespace(state=SimpleNamespace(request_id="test-pdf-route"))

        response = asyncio.run(compile_resume_pdf(body, request))

        self.assertEqual(response.body, b"%PDF-reportlab")
        self.assertEqual(response.headers.get("X-Outpost-Latex-Recovered"), "draft")
        compile_latex.assert_called_once()
        compile_reportlab.assert_called_once()

    def test_multipage_marker_allows_explicit_override(self) -> None:
        self.assertTrue(
            latex_allows_multiple_pages(
                "% OUTPOST_ALLOW_MULTIPAGE\n\\documentclass{article}"
            )
        )
        self.assertFalse(latex_allows_multiple_pages("\\documentclass{article}"))

    def test_renders_ats_friendly_html_without_tables(self) -> None:
        source = render_resume_html("Alex & Jordan", sample_draft())

        self.assertIn("<!doctype html>", source)
        self.assertIn("Alex &amp; Jordan", source)
        self.assertIn("<h2>Experience</h2>", source)
        self.assertIn("Example &amp; Co", source)
        self.assertIn("<h2>Skills</h2>", source)
        self.assertNotIn("<table", source.casefold())

    def test_reportlab_fallback_generates_pdf(self) -> None:
        pdf = compile_reportlab_pdf("Alex Example", sample_draft())

        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 1000)

    def test_ats_validation_flags_missing_contact_and_content(self) -> None:
        draft = sample_draft().model_copy(
            update={
                "contact": sample_draft().contact.model_copy(
                    update={"email": "", "phone": "", "linkedin": ""}
                ),
                "skills": [],
                "experiences": [],
                "projects": [],
            }
        )

        issues = validate_resume_for_ats("Alex", draft)
        codes = {issue["code"] for issue in issues}

        self.assertIn("missing_email", codes)
        self.assertIn("empty_phone", codes)
        self.assertIn("empty_linkedin", codes)
        self.assertIn("missing_experience", codes)
        self.assertIn("missing_skills", codes)

    @patch("app.resume_pdf.shutil.which", return_value="/usr/local/bin/tectonic")
    @patch("app.resume_pdf.subprocess.run")
    def test_compiles_in_untrusted_mode(self, run, _which) -> None:
        def create_pdf(command, **kwargs):
            outdir = Path(command[command.index("--outdir") + 1])
            (outdir / "resume.pdf").write_bytes(b"%PDF-1.7\ncompiled")
            return subprocess.CompletedProcess(command, 0, "", "")

        run.side_effect = create_pdf

        pdf = compile_latex_pdf(
            render_resume_latex("Alex", sample_draft()),
            compiler="tectonic",
            timeout=20,
        )

        self.assertTrue(pdf.startswith(b"%PDF-"))
        command = run.call_args.args[0]
        self.assertIn("--untrusted", command)
        self.assertEqual(run.call_args.kwargs["timeout"], 20)

    @patch("app.resume_pdf._page_count", side_effect=[2, 2, 1])
    @patch(
        "app.resume_pdf.compile_latex_pdf",
        side_effect=[b"%PDF-exact", b"%PDF-1", b"%PDF-2"],
    )
    def test_one_page_compile_retries_with_compaction(self, compile_pdf, _page_count) -> None:
        pdf = compile_one_page_resume_pdf("source", compiler="tectonic", timeout=20)

        self.assertEqual(pdf, b"%PDF-2")
        self.assertEqual(compile_pdf.call_count, 3)
        self.assertEqual(compile_pdf.call_args.kwargs["compact_level"], 1)

    @patch("app.resume_pdf._page_count", return_value=1)
    @patch("app.resume_pdf.compile_latex_pdf", return_value=b"%PDF-exact")
    def test_one_page_compile_preserves_an_exact_one_page_layout(
        self, compile_pdf, _page_count
    ) -> None:
        pdf = compile_one_page_resume_pdf("source", compiler="tectonic", timeout=20)

        self.assertEqual(pdf, b"%PDF-exact")
        compile_pdf.assert_called_once_with(
            "source",
            compiler="tectonic",
            timeout=20,
            compact_level=None,
        )

    @patch("app.resume_pdf._page_count", return_value=2)
    @patch("app.resume_pdf.compile_latex_pdf", return_value=b"%PDF-too-long")
    def test_one_page_compile_rejects_overcrowded_resume(self, compile_pdf, _page_count) -> None:
        with self.assertRaises(ResumeTooLong):
            compile_one_page_resume_pdf("source", compiler="tectonic", timeout=20)

        self.assertEqual(compile_pdf.call_count, 5)
