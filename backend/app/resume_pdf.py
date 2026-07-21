from __future__ import annotations

import json
import re
import shutil
import subprocess
from html import escape as html_escape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pypdf import PdfReader


class PdfCompilerUnavailable(RuntimeError):
    """The configured LaTeX compiler is not installed or available on PATH."""


class PdfCompilationFailed(RuntimeError):
    """Tectonic could not compile the server-generated resume source."""


class ResumeTooLong(RuntimeError):
    """The compiled resume still exceeds the one-page limit after compaction."""


class AtsValidationIssue(dict):
    """Dictionary shape for ATS-readiness warnings returned to the frontend."""


_LATEX_REPLACEMENTS = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_SPECIAL = re.compile(r"[\\&%$#_{}~^]")
_LATEX_BEGIN_DOCUMENT = r"\begin{document}"
_LATEX_END_DOCUMENT = r"\end{document}"
ALLOW_MULTIPAGE_MARKER = "% OUTPOST_ALLOW_MULTIPAGE"
_PAPER_OPTIONS = {"a4paper", "letterpaper", "legalpaper", "executivepaper"}
_LATEX_FENCE = re.compile(r"^\s*```(?:latex|tex)?\s*$", re.IGNORECASE)
_LATEX_LANGUAGE_PREFIX = re.compile(r"^\s*(?:latex|tex)\s*$", re.IGNORECASE)
_JSON_LATEX_KEYS = ("latexSource", "latex_source", "source", "document")
_LATEX_N_COMMAND_SUFFIXES = (
    "abla",
    "atural",
    "ewcommand",
    "ewcounter",
    "ewenvironment",
    "ewif",
    "ewlength",
    "ewline",
    "ewpage",
    "obreak",
    "ode",
    "oindent",
    "olinebreak",
    "onumber",
    "ormalcolor",
    "ormalfont",
    "ormalsize",
    "ull",
)
_SKILLS_INLINE_SEPARATOR = r"\,\textbullet\,\allowbreak{}"
_SKILLS_SEPARATOR_PATTERN = re.compile(
    r"\s*(?:(?:\\enspace|\\hspace\{0\.3em\}|\\,)\s*)?\\textbullet"
    r"(?:\s*(?:\\enspace|\\hspace\{0\.3em\}|\\,))?"
    r"(?:\s*\\allowbreak\{\})?\s*"
)
_SKILLS_INLINE_SKIP_WRAPPER = re.compile(
    r"\\(?:begin\{(?:itemize|enumerate|tabular|tabularx|longtable)\}|raggedright)",
    re.IGNORECASE,
)
_COMPACT_LAYOUTS = [
    {
        "margin": "0.5in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{6pt}{3pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=14pt,itemsep=1pt,topsep=1pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{9.2}{10.8}\selectfont",
        "name_size": r"\LARGE",
        "headline_size": r"\normalsize",
        "contact_size": r"\small",
        "header_name_gap": "2pt",
        "header_contact_gap": "3pt",
        "after_header_gap": "-3pt",
        "entry_gap": "1pt",
    },
    {
        "margin": "0.43in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{4pt}{2pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=12pt,itemsep=0pt,topsep=0pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{8.9}{10.1}\selectfont",
        "name_size": r"\large",
        "headline_size": r"\small",
        "contact_size": r"\footnotesize",
        "header_name_gap": "1pt",
        "header_contact_gap": "2pt",
        "after_header_gap": "-5pt",
        "entry_gap": "0pt",
    },
    {
        "margin": "0.36in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{3pt}{1.5pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=11pt,itemsep=0pt,topsep=0pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{8.5}{9.5}\selectfont",
        "name_size": r"\large",
        "headline_size": r"\footnotesize",
        "contact_size": r"\scriptsize",
        "header_name_gap": "0pt",
        "header_contact_gap": "1pt",
        "after_header_gap": "-7pt",
        "entry_gap": "0pt",
    },
    {
        "margin": "0.28in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{2pt}{1pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=9pt,itemsep=0pt,topsep=0pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{8.0}{8.8}\selectfont",
        "name_size": r"\large",
        "headline_size": r"\scriptsize",
        "contact_size": r"\tiny",
        "header_name_gap": "0pt",
        "header_contact_gap": "0pt",
        "after_header_gap": "-8pt",
        "entry_gap": "0pt",
    },
]
_EXPANDED_LAYOUTS = [
    {
        "margin": "0.5in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{7pt}{3.5pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=14pt,itemsep=1.5pt,topsep=1.5pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{9.5}{11.2}\selectfont",
        "name_size": r"\LARGE",
        "headline_size": r"\normalsize",
        "contact_size": r"\small",
        "header_name_gap": "2.5pt",
        "header_contact_gap": "3.5pt",
        "after_header_gap": "-2pt",
        "entry_gap": "1.5pt",
    },
    {
        "margin": "0.5in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{8.5pt}{4pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=14pt,itemsep=2pt,topsep=2pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{9.8}{11.7}\selectfont",
        "name_size": r"\LARGE",
        "headline_size": r"\normalsize",
        "contact_size": r"\small",
        "header_name_gap": "3pt",
        "header_contact_gap": "4pt",
        "after_header_gap": "-1pt",
        "entry_gap": "2pt",
    },
    {
        "margin": "0.5in",
        "section_spacing": r"\titlespacing*{\section}{0pt}{10pt}{4.5pt}",
        "list_spacing": r"\setlist[itemize]{leftmargin=14pt,itemsep=2.5pt,topsep=2.5pt,parsep=0pt,partopsep=0pt}",
        "body_size": r"\fontsize{10}{12}\selectfont",
        "name_size": r"\LARGE",
        "headline_size": r"\normalsize",
        "contact_size": r"\small",
        "header_name_gap": "3pt",
        "header_contact_gap": "5pt",
        "after_header_gap": "0pt",
        "entry_gap": "2.5pt",
    },
]
_RELAXED_COMPACT_LAYOUTS = {
    1: [
        {
            "margin": "0.44in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{4.3pt}{2.15pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=13pt,itemsep=0.2pt,topsep=0.2pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{8.95}{10.2}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\small",
            "contact_size": r"\footnotesize",
            "header_name_gap": "1.2pt",
            "header_contact_gap": "2.2pt",
            "after_header_gap": "-4.5pt",
            "entry_gap": "0.2pt",
        },
        {
            "margin": "0.46in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{5pt}{2.5pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=13pt,itemsep=0.5pt,topsep=0.5pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{9.05}{10.45}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\small",
            "contact_size": r"\footnotesize",
            "header_name_gap": "1.5pt",
            "header_contact_gap": "2.5pt",
            "after_header_gap": "-4pt",
            "entry_gap": "0.5pt",
        },
    ],
    2: [
        {
            "margin": "0.375in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{3.2pt}{1.6pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=11.5pt,itemsep=0pt,topsep=0pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{8.58}{9.6}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\footnotesize",
            "contact_size": r"\scriptsize",
            "header_name_gap": "0.2pt",
            "header_contact_gap": "1.2pt",
            "after_header_gap": "-6.5pt",
            "entry_gap": "0pt",
        },
        {
            "margin": "0.395in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{3.5pt}{1.75pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=11.5pt,itemsep=0.25pt,topsep=0.25pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{8.7}{9.8}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\footnotesize",
            "contact_size": r"\scriptsize",
            "header_name_gap": "0.5pt",
            "header_contact_gap": "1.5pt",
            "after_header_gap": "-6pt",
            "entry_gap": "0.25pt",
        },
    ],
    3: [
        {
            "margin": "0.30in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{2.2pt}{1.1pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=9.5pt,itemsep=0pt,topsep=0pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{8.1}{9}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\scriptsize",
            "contact_size": r"\tiny",
            "header_name_gap": "0pt",
            "header_contact_gap": "0.2pt",
            "after_header_gap": "-7.7pt",
            "entry_gap": "0pt",
        },
        {
            "margin": "0.32in",
            "section_spacing": r"\titlespacing*{\section}{0pt}{2.5pt}{1.25pt}",
            "list_spacing": r"\setlist[itemize]{leftmargin=10pt,itemsep=0.2pt,topsep=0.2pt,parsep=0pt,partopsep=0pt}",
            "body_size": r"\fontsize{8.25}{9.2}\selectfont",
            "name_size": r"\large",
            "headline_size": r"\scriptsize",
            "contact_size": r"\tiny",
            "header_name_gap": "0.2pt",
            "header_contact_gap": "0.5pt",
            "after_header_gap": "-7.3pt",
            "entry_gap": "0.2pt",
        },
    ],
}


def latex_escape(value: Any) -> str:
    normalized = " ".join(
        str(value or "")
        .replace("\u2011", "-")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .split()
    )
    return _LATEX_SPECIAL.sub(
        lambda match: _LATEX_REPLACEMENTS[match.group(0)], normalized
    )


def _joined(values: list[Any], separator: str) -> str:
    return separator.join(latex_escape(value) for value in values if value)


def _inline_skills_latex(values: list[Any]) -> str:
    return _wrap_inline_skills_source(_joined(values, _SKILLS_INLINE_SEPARATOR))


def _wrap_inline_skills_source(content: str) -> str:
    body = re.sub(r"(?:\s*\\par\s*)+\Z", "", content.strip()).strip()
    if not body:
        return ""
    return "{\\raggedright\\emergencystretch=2em\\relax\n" f"{body}\n" "\\par}"


def _layout(level: int = 0) -> dict[str, str]:
    return _COMPACT_LAYOUTS[max(0, min(level, len(_COMPACT_LAYOUTS) - 1))]


def _has_latex_package(preamble: str, package: str) -> bool:
    for match in re.finditer(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}", preamble):
        packages = [item.strip() for item in match.group(1).split(",")]
        if package in packages:
            return True
    return False


def _normalize_option_list(options: str, *, ensure_a4: bool = False) -> str:
    values = [item.strip() for item in options.split(",") if item.strip()]
    normalized: list[str] = []
    saw_paper = False
    for value in values:
        if value == "letterpaper":
            normalized.append("a4paper")
            saw_paper = True
        else:
            normalized.append(value)
            if value in _PAPER_OPTIONS:
                saw_paper = True
    if ensure_a4 and not saw_paper:
        normalized.insert(0, "a4paper")
    return ",".join(normalized)


def _normalize_a4_geometry(source: str) -> str:
    def documentclass(match: re.Match[str]) -> str:
        return rf"\documentclass[{_normalize_option_list(match.group(1), ensure_a4=True)}]{{article}}"

    def geometry_options(match: re.Match[str]) -> str:
        return rf"\usepackage[{_normalize_option_list(match.group(1), ensure_a4=True)}]{{geometry}}"

    normalized = re.sub(
        r"\\documentclass\[([^\]]*)\]\{article\}",
        documentclass,
        source,
    )
    normalized = re.sub(
        r"\\documentclass\{article\}",
        r"\\documentclass[a4paper]{article}",
        normalized,
    )
    normalized = re.sub(
        r"\\usepackage\[([^\]]*)\]\{geometry\}",
        geometry_options,
        normalized,
    )
    normalized = re.sub(
        r"\\usepackage\{geometry\}",
        r"\\usepackage[a4paper]{geometry}",
        normalized,
    )
    return normalized


def _geometry_options_with_margin(options: str, margin: str) -> str:
    margin_prefixes = (
        "margin=",
        "left=",
        "right=",
        "top=",
        "bottom=",
        "hmargin=",
        "vmargin=",
        "inner=",
        "outer=",
    )
    values = [item.strip() for item in options.split(",") if item.strip()]
    next_values: list[str] = []
    saw_paper = False
    for value in values:
        if value in _PAPER_OPTIONS:
            if not saw_paper:
                next_values.append("a4paper")
                saw_paper = True
            continue
        if value.startswith(margin_prefixes):
            continue
        next_values.append(value)
    if not saw_paper:
        next_values.insert(0, "a4paper")
    next_values.append(f"margin={margin}")
    return ",".join(next_values)


def _json_latex_source(source: str) -> str | None:
    try:
        value = json.loads(source)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in _JSON_LATEX_KEYS:
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate
    return None


def _strip_latex_wrappers(source: str) -> str:
    repaired = source.replace("\ufeff", "").replace("\u200b", "").strip()
    for _ in range(3):
        before = repaired
        decoded = _json_latex_source(repaired)
        if decoded is not None:
            repaired = decoded.replace("\ufeff", "").replace("\u200b", "").strip()

        lines = repaired.splitlines()
        if (
            len(lines) >= 2
            and _LATEX_FENCE.fullmatch(lines[0])
            and lines[-1].strip() == "```"
        ):
            repaired = "\n".join(lines[1:-1]).strip()
            lines = repaired.splitlines()

        if (
            len(lines) >= 2
            and _LATEX_LANGUAGE_PREFIX.fullmatch(lines[0])
            and any("documentclass" in line for line in lines[1:4])
        ):
            repaired = "\n".join(lines[1:]).strip()

        if (
            len(repaired) >= 2
            and repaired[0] == repaired[-1] == "'"
            and "documentclass" in repaired
        ):
            repaired = repaired[1:-1].strip()

        if repaired == before:
            break
    return repaired


def _replace_serialized_newline_markers(source: str, pattern: str) -> str:
    def replace_marker(match: re.Match[str]) -> str:
        suffix_match = re.match(r"[A-Za-z@]+", source[match.end() :])
        suffix = suffix_match.group(0) if suffix_match else ""
        if suffix.startswith(_LATEX_N_COMMAND_SUFFIXES):
            return match.group(0)
        return "\n"

    return re.sub(pattern, replace_marker, source)


def _repair_serialized_latex_source(source: str) -> str:
    """Recover common LLM/JSON wrappers before treating a value as TeX source."""

    repaired = _strip_latex_wrappers(source)

    # Some providers return a JSON-escaped document as text. In that form each
    # command begins with two literal backslashes, which makes `\\documentclass`
    # an invalid command at the first line of the generated .tex file.
    was_double_escaped = bool(
        re.search(r"(?m)^\s*\\\\documentclass\b", repaired)
    )
    if was_double_escaped:
        repaired = _replace_serialized_newline_markers(repaired, r"(?:\\\\r)?\\\\n")
        repaired = re.sub(r"\\\\(?=[A-Za-z@]+)", r"\\", repaired)

    # Likewise, a doubly serialized payload can contain literal `\\n` separators
    # instead of line breaks. Replace only obvious separators, not commands such
    # as `\normalsize` or `\newcommand` that happen to start with "\n".
    repaired = _replace_serialized_newline_markers(repaired, r"(?:\\r)?\\n")
    return repaired


def normalize_resume_latex_source(source: str) -> str:
    """Keep user/LLM LaTeX compileable with the resume section rule styling."""

    normalized = _normalize_a4_geometry(
        re.sub(
            r"\\definecolor\{resumeaccent\}\{HTML\}\{6F48D9\}",
            r"\\definecolor{resumeaccent}{HTML}{9CA3AF}",
            re.sub(
                r"\\titlerule(?:\[[^\]]+\])?",
                r"\\titlerule",
                _repair_serialized_latex_source(source),
            ),
            flags=re.IGNORECASE,
        )
    )
    if (
        not normalized
        or _LATEX_BEGIN_DOCUMENT not in normalized
        or _LATEX_END_DOCUMENT not in normalized
    ):
        return normalized
    preamble, document = normalized.split(_LATEX_BEGIN_DOCUMENT, 1)
    if r"\section" not in document or r"\titleformat{\section}" in preamble:
        return normalized

    additions: list[str] = []
    if not _has_latex_package(preamble, "xcolor"):
        additions.append(r"\usepackage{xcolor}")
    if not _has_latex_package(preamble, "titlesec"):
        additions.append(r"\usepackage{titlesec}")
    if r"\definecolor{resumeaccent}" not in preamble:
        additions.append(r"\definecolor{resumeaccent}{HTML}{9CA3AF}")
    additions.extend(
        [
            r"\titleformat{\section}{\large\bfseries}{}{0pt}{}[\color{resumeaccent}\titlerule]",
            r"\titlespacing*{\section}{0pt}{6pt}{3pt}",
        ]
    )
    return (
        f"{preamble.rstrip()}\n"
        f"{chr(10).join(additions)}\n"
        f"{_LATEX_BEGIN_DOCUMENT}{document}"
    )


def latex_allows_multiple_pages(source: str) -> bool:
    first_lines = source.lstrip().splitlines()[:5]
    return any(line.strip() == ALLOW_MULTIPAGE_MARKER for line in first_lines)


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _html_text(value: Any) -> str:
    return html_escape(_text(value), quote=True)


def _html_list(items: list[Any]) -> str:
    values = [_html_text(item) for item in items if _text(item)]
    if not values:
        return ""
    return "<ul>" + "".join(f"<li>{item}</li>" for item in values) + "</ul>"


def _contact_items(draft: Any) -> list[str]:
    return [
        draft.contact.email,
        draft.contact.location,
        draft.contact.phone if draft.contact.show_phone else "",
        draft.contact.linkedin if draft.contact.show_linkedin else "",
        draft.contact.website,
    ]


def render_resume_html(full_name: str, draft: Any) -> str:
    """Render a simple ATS-friendly HTML resume for WeasyPrint."""

    contact_items = [_html_text(item) for item in _contact_items(draft) if _text(item)]
    sections: list[str] = []
    if draft.visibility.summary and draft.summary:
        sections.append(
            f"<section><h2>Profile</h2><p>{_html_text(draft.summary)}</p></section>"
        )
    if draft.visibility.experience and draft.experiences:
        entries = []
        for item in draft.experiences:
            heading = _html_text(item.title or item.company)
            dates = _html_text(item.dates)
            organization = " | ".join(
                _html_text(value) for value in [item.company, item.location] if _text(value)
            )
            organization_markup = f'<p class="muted">{organization}</p>' if organization else ""
            description_markup = f"<p>{_html_text(item.description)}</p>" if item.description else ""
            entries.append(
                "<article>"
                f"<div class=\"entry-head\"><h3>{heading}</h3><span>{dates}</span></div>"
                f"{organization_markup}"
                f"{description_markup}"
                f"{_html_list(item.highlights)}"
                "</article>"
            )
        sections.append(f"<section><h2>Experience</h2>{''.join(entries)}</section>")
    if draft.visibility.projects and draft.projects:
        entries = []
        for item in draft.projects:
            role_markup = f'<p class="muted">{_html_text(item.role)}</p>' if item.role else ""
            description_markup = f"<p>{_html_text(item.description)}</p>" if item.description else ""
            entries.append(
                "<article>"
                f"<div class=\"entry-head\"><h3>{_html_text(item.name)}</h3><span>{_html_text(item.dates)}</span></div>"
                f"{role_markup}"
                f"{description_markup}"
                "</article>"
            )
        sections.append(f"<section><h2>Projects</h2>{''.join(entries)}</section>")
    if draft.visibility.education and draft.education:
        entries = []
        for item in draft.education:
            detail = " | ".join(
                _html_text(value) for value in [item.degree, item.location] if _text(value)
            )
            detail_markup = f'<p class="muted">{detail}</p>' if detail else ""
            description_markup = f"<p>{_html_text(item.description)}</p>" if item.description else ""
            entries.append(
                "<article>"
                f"<div class=\"entry-head\"><h3>{_html_text(item.institution)}</h3><span>{_html_text(item.dates)}</span></div>"
                f"{detail_markup}"
                f"{description_markup}"
                "</article>"
            )
        sections.append(f"<section><h2>Education</h2>{''.join(entries)}</section>")
    if draft.visibility.additional_sections and draft.additional_sections:
        for section in draft.additional_sections:
            sections.append(
                f"<section><h2>{_html_text(section.title)}</h2>{_html_list(section.items)}</section>"
            )
    if draft.visibility.skills and draft.skills:
        skills = " | ".join(_html_text(skill) for skill in draft.skills if _text(skill))
        if skills:
            sections.append(f"<section><h2>Skills</h2><p>{skills}</p></section>")

    contact_markup = "".join(f"<li>{item}</li>" for item in contact_items)
    headline_markup = f"<p>{_html_text(draft.headline)}</p>" if draft.headline else ""
    contact_list_markup = f"<ul>{contact_markup}</ul>" if contact_markup else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{_html_text(full_name)} Resume</title>
  <style>
    @page {{ size: Letter; margin: 0.55in; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: #111827;
      font-family: Arial, Helvetica, sans-serif;
      font-size: 9.6pt;
      line-height: 1.34;
    }}
    header {{ text-align: center; margin-bottom: 12pt; }}
    h1 {{ margin: 0; font-size: 19pt; line-height: 1.1; }}
    header p {{ margin: 2pt 0 4pt; color: #374151; font-size: 10pt; }}
    header ul {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: block;
      color: #374151;
      font-size: 8.7pt;
    }}
    header li {{ display: inline; }}
    header li + li::before {{ content: " | "; color: #6b7280; }}
    section {{ margin-top: 8pt; break-inside: avoid; }}
    h2 {{
      margin: 0 0 3pt;
      padding-bottom: 2pt;
      border-bottom: 0.6pt solid #9CA3AF;
      color: #111827;
      font-size: 10.6pt;
      text-transform: uppercase;
      letter-spacing: 0;
    }}
    article {{ margin-top: 5pt; break-inside: avoid; }}
    h3 {{ margin: 0; font-size: 9.9pt; }}
    p {{ margin: 2pt 0 0; }}
    .entry-head {{ display: flex; justify-content: space-between; gap: 12pt; }}
    .entry-head span {{ color: #4b5563; white-space: nowrap; font-size: 8.7pt; }}
    .muted {{ color: #4b5563; font-style: italic; }}
    ul {{ margin: 2pt 0 0 13pt; padding: 0; }}
    li {{ margin: 1pt 0; }}
  </style>
</head>
<body>
  <header>
    <h1>{_html_text(full_name)}</h1>
    {headline_markup}
    {contact_list_markup}
  </header>
  {''.join(sections)}
</body>
</html>"""


def validate_resume_for_ats(full_name: str, draft: Any) -> list[dict[str, str]]:
    """Return lightweight validation issues for the generated resume template."""

    issues: list[dict[str, str]] = []
    if not _text(full_name):
        issues.append({"level": "error", "code": "missing_name", "message": "Add a name before generating the PDF."})
    if not _text(draft.contact.email):
        issues.append({"level": "warning", "code": "missing_email", "message": "Add an email address so ATS systems can identify contact details."})
    if draft.contact.show_phone and not _text(draft.contact.phone):
        issues.append({"level": "warning", "code": "empty_phone", "message": "Phone is enabled but no phone number is present."})
    if draft.contact.show_linkedin and not _text(draft.contact.linkedin):
        issues.append({"level": "warning", "code": "empty_linkedin", "message": "LinkedIn is enabled but no profile URL is present."})
    if not draft.experiences and not draft.projects:
        issues.append({"level": "warning", "code": "missing_experience", "message": "Add experience or projects before sending this resume."})
    if not draft.skills:
        issues.append({"level": "warning", "code": "missing_skills", "message": "Add a skills section for better ATS matching."})
    if len(draft.skills) > 40:
        issues.append({"level": "warning", "code": "large_skill_list", "message": "Consider trimming the skills list to the most relevant keywords."})
    return issues


def compile_weasyprint_pdf(full_name: str, draft: Any) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as error:  # pragma: no cover - environment dependent
        raise PdfCompilerUnavailable(
            "WeasyPrint is not available. Install backend dependencies and native GTK/Pango libraries, then restart the API."
        ) from error

    pdf = HTML(string=render_resume_html(full_name, draft)).write_pdf()
    if not pdf.startswith(b"%PDF-"):
        raise PdfCompilationFailed("WeasyPrint returned an invalid PDF file.")
    return pdf


def compile_reportlab_pdf(full_name: str, draft: Any) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import (
            ListFlowable,
            ListItem,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
        )
    except ImportError as error:  # pragma: no cover - environment dependent
        raise PdfCompilerUnavailable(
            "ReportLab is not installed. Install backend dependencies, then restart the API."
        ) from error

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.55 * inch,
        leftMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
        title=f"{_text(full_name)} Resume",
        author=_text(full_name),
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ResumeName",
            parent=styles["Title"],
            alignment=TA_CENTER,
            fontName="Helvetica-Bold",
            fontSize=19,
            leading=22,
            spaceAfter=2,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeHeadline",
            parent=styles["Normal"],
            alignment=TA_CENTER,
            fontName="Helvetica",
            fontSize=9.5,
            leading=11,
            textColor=colors.HexColor("#374151"),
            spaceAfter=3,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeContact",
            parent=styles["Normal"],
            alignment=TA_CENTER,
            fontName="Helvetica",
            fontSize=8.2,
            leading=10,
            textColor=colors.HexColor("#374151"),
            spaceAfter=9,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeSection",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10.3,
            leading=12,
            textColor=colors.HexColor("#111827"),
            borderColor=colors.HexColor("#9CA3AF"),
            borderWidth=0,
            borderPadding=0,
            spaceBefore=7,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11.5,
            spaceAfter=2,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeMuted",
            parent=styles["ResumeBody"],
            fontName="Helvetica-Oblique",
            textColor=colors.HexColor("#4b5563"),
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResumeEntry",
            parent=styles["ResumeBody"],
            fontName="Helvetica-Bold",
            spaceBefore=3,
        )
    )

    story: list[Any] = [
        Paragraph(_html_text(full_name), styles["ResumeName"]),
    ]
    if draft.headline:
        story.append(Paragraph(_html_text(draft.headline), styles["ResumeHeadline"]))
    contact_line = " | ".join(_html_text(item) for item in _contact_items(draft) if _text(item))
    if contact_line:
        story.append(Paragraph(contact_line, styles["ResumeContact"]))

    def add_section(title: str) -> None:
        story.append(Paragraph(_html_text(title).upper(), styles["ResumeSection"]))

    def add_bullets(items: list[str]) -> None:
        values = [_html_text(item) for item in items if _text(item)]
        if values:
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(value, styles["ResumeBody"])) for value in values],
                    bulletType="bullet",
                    leftIndent=14,
                    bulletFontSize=7,
                    bulletOffsetY=1,
                )
            )

    if draft.visibility.summary and draft.summary:
        add_section("Profile")
        story.append(Paragraph(_html_text(draft.summary), styles["ResumeBody"]))
    if draft.visibility.experience and draft.experiences:
        add_section("Experience")
        for item in draft.experiences:
            heading = _html_text(item.title or item.company)
            dates = _html_text(item.dates)
            heading_line = f"{heading} - {dates}" if dates else heading
            story.append(Paragraph(heading_line, styles["ResumeEntry"]))
            organization = " | ".join(_html_text(value) for value in [item.company, item.location] if _text(value))
            if organization:
                story.append(Paragraph(organization, styles["ResumeMuted"]))
            if item.description:
                story.append(Paragraph(_html_text(item.description), styles["ResumeBody"]))
            add_bullets(item.highlights)
    if draft.visibility.projects and draft.projects:
        add_section("Projects")
        for item in draft.projects:
            heading = _html_text(item.name)
            dates = _html_text(item.dates)
            heading_line = f"{heading} - {dates}" if dates else heading
            story.append(Paragraph(heading_line, styles["ResumeEntry"]))
            if item.role:
                story.append(Paragraph(_html_text(item.role), styles["ResumeMuted"]))
            if item.description:
                story.append(Paragraph(_html_text(item.description), styles["ResumeBody"]))
    if draft.visibility.education and draft.education:
        add_section("Education")
        for item in draft.education:
            heading = _html_text(item.institution)
            dates = _html_text(item.dates)
            heading_line = f"{heading} - {dates}" if dates else heading
            story.append(Paragraph(heading_line, styles["ResumeEntry"]))
            detail = " | ".join(_html_text(value) for value in [item.degree, item.location] if _text(value))
            if detail:
                story.append(Paragraph(detail, styles["ResumeMuted"]))
            if item.description:
                story.append(Paragraph(_html_text(item.description), styles["ResumeBody"]))
    if draft.visibility.additional_sections and draft.additional_sections:
        for section in draft.additional_sections:
            add_section(section.title)
            add_bullets(section.items)
    if draft.visibility.skills and draft.skills:
        add_section("Skills")
        story.append(Paragraph(" | ".join(_html_text(skill) for skill in draft.skills if _text(skill)), styles["ResumeBody"]))

    story.append(Spacer(1, 0))
    document.build(story)
    pdf = buffer.getvalue()
    if not pdf.startswith(b"%PDF-"):
        raise PdfCompilationFailed("ReportLab returned an invalid PDF file.")
    return pdf


def _source_with_layout(
    source: str,
    layout: dict[str, str],
    *,
    preserve_margins: bool = True,
) -> str:
    replacements = {
        r"\titlespacing*{\section}{0pt}{6pt}{3pt}": layout["section_spacing"],
        r"\titlespacing*{\section}{0pt}{5pt}{3pt}": layout["section_spacing"],
        r"\setlist[itemize]{leftmargin=14pt,itemsep=1pt,topsep=1pt,parsep=0pt,partopsep=0pt}": layout["list_spacing"],
        r"\setlist[itemize]{leftmargin=*,nosep}": layout["list_spacing"],
        r"\fontsize{9.2}{10.8}\selectfont": layout["body_size"],
        r"\fontsize{9.2pt}{10.8pt}\selectfont": layout["body_size"],
        r"{\LARGE\bfseries\color{resumeheading}": rf"{{{layout['name_size']}\bfseries\color{{resumeheading}}",
        r"{\normalsize\color{resumemuted}": rf"{{{layout['headline_size']}\color{{resumemuted}}",
        r"{\small ": rf"{{{layout['contact_size']} ",
        r"\vspace{2pt}": rf"\vspace{{{layout['header_name_gap']}}}",
        r"\vspace{3pt}": rf"\vspace{{{layout['header_contact_gap']}}}",
        r"\vspace{-3pt}": rf"\vspace{{{layout['after_header_gap']}}}",
        r"\vspace{1pt}": rf"\vspace{{{layout['entry_gap']}}}",
    }
    if not preserve_margins:
        replacements.update(
            {
                r"\usepackage[a4paper,margin=0.5in]{geometry}": rf"\usepackage[a4paper,margin={layout['margin']}]" + "{geometry}",
                r"\usepackage[letterpaper,margin=0.5in]{geometry}": rf"\usepackage[a4paper,margin={layout['margin']}]" + "{geometry}",
                r"\usepackage[a4paper,margin=0.7in]{geometry}": rf"\usepackage[a4paper,margin={layout['margin']}]" + "{geometry}",
                r"\usepackage[margin=0.7in]{geometry}": rf"\usepackage[a4paper,margin={layout['margin']}]" + "{geometry}",
            }
        )
    # A previous fit pass may have persisted a tighter preset into the source.
    # Normalize every known preset before applying the requested level so a
    # later repair can loosen the page instead of remaining stuck at 8pt.
    known_layouts = [*_COMPACT_LAYOUTS, *_EXPANDED_LAYOUTS]
    for layouts in _RELAXED_COMPACT_LAYOUTS.values():
        known_layouts.extend(layouts)
    for known_layout in known_layouts:
        replacements[known_layout["section_spacing"]] = layout["section_spacing"]
        replacements[known_layout["list_spacing"]] = layout["list_spacing"]
        replacements[known_layout["body_size"]] = layout["body_size"]
        replacements[
            rf"{{{known_layout['name_size']}\bfseries\color{{resumeheading}}"
        ] = rf"{{{layout['name_size']}\bfseries\color{{resumeheading}}"
        replacements[
            rf"{{{known_layout['headline_size']}\color{{resumemuted}}"
        ] = rf"{{{layout['headline_size']}\color{{resumemuted}}"
        replacements[rf"{{{known_layout['contact_size']} "] = rf"{{{layout['contact_size']} "
    compacted = source
    for old, new in replacements.items():
        compacted = compacted.replace(old, new)
    if not preserve_margins:
        compacted = re.sub(
            r"\\usepackage\[([^\]]*)\]\{geometry\}",
            lambda match: rf"\usepackage[{_geometry_options_with_margin(match.group(1), layout['margin'])}]{{geometry}}",
            compacted,
        )
    return compacted


def _compact_source(source: str, level: int) -> str:
    return _source_with_layout(source, _layout(level))


def compact_resume_latex_source(source: str, compact_level: int | None = None) -> str:
    """Return normalized resume LaTeX with compact spacing and preserved margins."""

    level = 0 if compact_level is None else compact_level
    return _compact_source(optimize_resume_skills_wrapping(source), level)


def expand_resume_latex_source(source: str, expansion_level: int) -> str:
    """Expand a sparse resume layout without exceeding professional CV sizing."""

    index = max(0, min(expansion_level - 1, len(_EXPANDED_LAYOUTS) - 1))
    return _source_with_layout(
        optimize_resume_skills_wrapping(source),
        _EXPANDED_LAYOUTS[index],
    )


def optimize_resume_skills_wrapping(source: str) -> str:
    """Keep inline Skills content within the page margins."""

    normalized = normalize_resume_latex_source(source)
    skills_section = re.compile(
        r"(\\section\*?\{\s*Skills\s*\})(.*?)(?=\\section\*?\{|\\end\{document\})",
        re.IGNORECASE | re.DOTALL,
    )

    def wrap_skills_body(match: re.Match[str]) -> str:
        heading, body = match.group(1), match.group(2)
        compacted_body = _SKILLS_SEPARATOR_PATTERN.sub(
            lambda _match: _SKILLS_INLINE_SEPARATOR,
            body,
        )
        if _SKILLS_INLINE_SKIP_WRAPPER.search(compacted_body):
            return f"{heading}{compacted_body}"
        return f"{heading}\n{_wrap_inline_skills_source(compacted_body)}\n"

    return skills_section.sub(wrap_skills_body, normalized)


def relax_compacted_resume_latex_source(
    source: str, compact_level: int, relaxation_step: int
) -> str:
    """Use spare room within a compact preset without jumping to two pages."""

    layouts = _RELAXED_COMPACT_LAYOUTS.get(compact_level)
    if not layouts:
        return compact_resume_latex_source(source, compact_level)
    index = max(0, min(relaxation_step - 1, len(layouts) - 1))
    return _source_with_layout(optimize_resume_skills_wrapping(source), layouts[index])


def render_resume_latex(full_name: str, draft: Any, *, compact_level: int = 0) -> str:
    layout = _layout(compact_level)
    contact = [
        draft.contact.email,
        draft.contact.location,
        draft.contact.phone if draft.contact.show_phone else "",
        draft.contact.linkedin if draft.contact.show_linkedin else "",
        draft.contact.website,
    ]
    lines = [
        r"\documentclass[10pt,a4paper]{article}",
        rf"\usepackage[a4paper,margin={layout['margin']}]" + "{geometry}",
        r"\usepackage[T1]{fontenc}",
        r"\usepackage{lmodern}",
        r"\usepackage{xcolor}",
        r"\usepackage{enumitem}",
        r"\usepackage{titlesec}",
        r"\usepackage[hidelinks]{hyperref}",
        r"\usepackage{microtype}",
        r"\pagestyle{empty}",
        r"\setlength{\parindent}{0pt}",
        r"\setlength{\parskip}{0pt}",
        r"\raggedbottom",
        r"\definecolor{resumeheading}{HTML}{202936}",
        r"\definecolor{resumeaccent}{HTML}{9CA3AF}",
        r"\definecolor{resumemuted}{HTML}{5F6878}",
        r"\titleformat{\section}{\large\bfseries\color{resumeheading}}{}{0pt}{}[\color{resumeaccent}\titlerule]",
        layout["section_spacing"],
        layout["list_spacing"],
        r"\begin{document}",
        layout["body_size"],
        r"\begin{center}",
        rf"{{{layout['name_size']}\bfseries\color{{resumeheading}} {latex_escape(full_name)}}}\par",
        rf"\vspace{{{layout['header_name_gap']}}}",
        rf"{{{layout['headline_size']}\color{{resumemuted}} {latex_escape(draft.headline)}}}\par",
    ]
    contact_line = _joined(contact, r" \enspace\textbar\enspace ")
    if contact_line:
        lines.extend([rf"\vspace{{{layout['header_contact_gap']}}}", rf"{{{layout['contact_size']} {contact_line}}}\par"])
    lines.extend([r"\end{center}", rf"\vspace{{{layout['after_header_gap']}}}"])

    if draft.visibility.summary and draft.summary:
        lines.extend(
            [r"\section*{Profile}", latex_escape(draft.summary), r"\par"]
        )

    if draft.visibility.experience and draft.experiences:
        lines.append(r"\section*{Experience}")
        for item in draft.experiences:
            heading = latex_escape(item.title or item.company)
            lines.append(
                rf"\textbf{{{heading}}} \hfill {{\small {latex_escape(item.dates)}}}\par"
            )
            organization = _joined(
                [item.company, item.location], r" \enspace\textbullet\enspace "
            )
            if organization:
                lines.append(rf"{{\itshape\color{{resumemuted}} {organization}}}\par")
            if item.description:
                lines.extend([latex_escape(item.description), r"\par"])
            if item.highlights:
                lines.append(r"\begin{itemize}")
                lines.extend(rf"\item {latex_escape(value)}" for value in item.highlights)
                lines.append(r"\end{itemize}")
            lines.append(rf"\vspace{{{layout['entry_gap']}}}")

    if draft.visibility.projects and draft.projects:
        lines.append(r"\section*{Projects}")
        for item in draft.projects:
            lines.append(
                rf"\textbf{{{latex_escape(item.name)}}} \hfill {{\small {latex_escape(item.dates)}}}\par"
            )
            if item.role:
                lines.append(
                    rf"{{\itshape\color{{resumemuted}} {latex_escape(item.role)}}}\par"
                )
            if item.description:
                lines.extend([latex_escape(item.description), r"\par"])
            lines.append(rf"\vspace{{{layout['entry_gap']}}}")

    if draft.visibility.education and draft.education:
        lines.append(r"\section*{Education}")
        for item in draft.education:
            lines.append(
                rf"\textbf{{{latex_escape(item.institution)}}} \hfill {{\small {latex_escape(item.dates)}}}\par"
            )
            detail = _joined(
                [item.degree, item.location], r" \enspace\textbullet\enspace "
            )
            if detail:
                lines.append(rf"{{\color{{resumemuted}} {detail}}}\par")
            if item.description:
                lines.extend([latex_escape(item.description), r"\par"])
            lines.append(rf"\vspace{{{layout['entry_gap']}}}")

    if draft.visibility.additional_sections and draft.additional_sections:
        for section in draft.additional_sections:
            lines.append(rf"\section*{{{latex_escape(section.title)}}}")
            if section.items:
                lines.append(r"\begin{itemize}")
                lines.extend(rf"\item {latex_escape(item)}" for item in section.items)
                lines.append(r"\end{itemize}")

    if draft.visibility.skills and draft.skills:
        skills = _inline_skills_latex(draft.skills)
        if not skills:
            lines.append(r"\end{document}")
            return "\n".join(lines)
        lines.extend(
            [
                r"\section*{Skills}",
                skills,
            ]
        )

    lines.append(r"\end{document}")
    return "\n".join(lines)


def _page_count(pdf: bytes) -> int:
    try:
        return len(PdfReader(BytesIO(pdf)).pages)
    except Exception as error:  # pragma: no cover - pypdf exception types vary
        raise PdfCompilationFailed("The compiled PDF page count could not be inspected.") from error


def compile_latex_pdf(
    source: str,
    *,
    compiler: str,
    timeout: int,
    compact_level: int | None = 0,
) -> bytes:
    executable = shutil.which(compiler)
    if executable is None:
        raise PdfCompilerUnavailable(
            f"The configured LaTeX compiler '{compiler}' is not installed."
        )

    with TemporaryDirectory(prefix="outpost-resume-pdf-") as directory:
        working_directory = Path(directory)
        source_path = working_directory / "resume.tex"
        output_path = working_directory / "resume.pdf"
        normalized_source = optimize_resume_skills_wrapping(source)
        source_path.write_text(
            normalized_source
            if compact_level is None
            else _compact_source(normalized_source, compact_level),
            encoding="utf-8",
        )
        try:
            completed = subprocess.run(
                [
                    executable,
                    "--untrusted",
                    "--color",
                    "never",
                    "--chatter",
                    "minimal",
                    "--outdir",
                    str(working_directory),
                    str(source_path),
                ],
                cwd=working_directory,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise PdfCompilationFailed(
                f"LaTeX compilation exceeded the {timeout}-second limit."
            ) from error
        if completed.returncode != 0 or not output_path.is_file():
            diagnostic = " ".join(
                (completed.stderr or completed.stdout or "unknown compiler error").split()
            )[:2_000]
            raise PdfCompilationFailed(diagnostic)
        pdf = output_path.read_bytes()
        if not pdf.startswith(b"%PDF-"):
            raise PdfCompilationFailed("The compiler returned an invalid PDF file.")
        return pdf


def compile_one_page_resume_pdf(source: str, *, compiler: str, timeout: int) -> bytes:
    exact_pdf = compile_latex_pdf(
        source,
        compiler=compiler,
        timeout=timeout,
        compact_level=None,
    )
    if _page_count(exact_pdf) <= 1:
        return exact_pdf
    for compact_level in range(len(_COMPACT_LAYOUTS)):
        pdf = compile_latex_pdf(
            source,
            compiler=compiler,
            timeout=timeout,
            compact_level=compact_level,
        )
        if _page_count(pdf) <= 1:
            return pdf
    raise ResumeTooLong(
        "This resume is too long for one page after compacting spacing. "
        "Remove or shorten content before downloading."
    )


def compile_resume_latex_with_fallback(
    source: str,
    fallback_source: str,
    *,
    compiler: str,
    timeout: int,
) -> tuple[bytes, bool]:
    """Compile edited source, rebuilding from the validated draft if it is invalid.

    The fallback protects the PDF preview from an invalid transient code-editor or
    LLM response. It deliberately does not hide page-length failures, which still
    require the user to shorten the visible resume content.
    """

    def compile_source(candidate: str) -> bytes:
        if latex_allows_multiple_pages(candidate):
            return compile_latex_pdf(candidate, compiler=compiler, timeout=timeout)
        return compile_one_page_resume_pdf(candidate, compiler=compiler, timeout=timeout)

    try:
        return compile_source(source), False
    except PdfCompilationFailed:
        if normalize_resume_latex_source(source) == normalize_resume_latex_source(
            fallback_source
        ):
            raise
        return compile_source(fallback_source), True


def compile_exact_one_page_resume_pdf(
    source: str, *, compiler: str, timeout: int
) -> bytes:
    """Compile the supplied layout unchanged and require exactly one PDF page."""

    pdf = compile_latex_pdf(
        source,
        compiler=compiler,
        timeout=timeout,
        compact_level=None,
    )
    if _page_count(pdf) > 1:
        raise ResumeTooLong("The expanded resume layout exceeds one A4 page.")
    return pdf
