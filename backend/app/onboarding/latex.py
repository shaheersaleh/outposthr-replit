from __future__ import annotations

from collections.abc import Iterable

from .schemas import ProfileDraft


LATEX_ESCAPES = {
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


def escape_latex(value: str | None) -> str:
    if not value:
        return ""
    return "".join(LATEX_ESCAPES.get(character, character) for character in value)


def _date_range(start: str | None, end: str | None) -> str:
    return " -- ".join(escape_latex(value) for value in (start, end) if value)


def _section(title: str, content: Iterable[str]) -> list[str]:
    lines = [line for line in content if line]
    if not lines:
        return []
    return [rf"\section*{{{escape_latex(title)}}}", *lines]


def render_profile_draft_latex(draft: ProfileDraft) -> str:
    """Render the validated agent output as a standalone, compilable LaTeX resume."""
    contact = draft.contact_info
    name = escape_latex(contact.full_name or "Resume")
    contact_values = [
        escape_latex(value)
        for value in (
            str(contact.email) if contact.email else None,
            contact.phone,
            contact.linkedin_url,
            contact.website_url,
        )
        if value
    ]
    lines = [
        r"\documentclass[10pt,a4paper]{article}",
        r"\usepackage[a4paper,margin=0.7in]{geometry}",
        r"\usepackage[T1]{fontenc}",
        r"\usepackage{enumitem}",
        r"\usepackage[hidelinks]{hyperref}",
        r"\setlength{\parindent}{0pt}",
        r"\setlist[itemize]{leftmargin=*,nosep}",
        r"\pagenumbering{gobble}",
        r"\begin{document}",
        r"\begin{center}",
        rf"{{\LARGE\textbf{{{name}}}}}",
    ]
    if contact_values:
        lines.extend([r"\smallskip", r" \quad ".join(contact_values)])
    lines.extend([r"\end{center}", ""])

    education_lines: list[str] = []
    for item in draft.education:
        dates = _date_range(item.start_date, item.end_date)
        heading = rf"\textbf{{{escape_latex(item.institution)}}}"
        if dates:
            heading += rf"\hfill {dates}"
        education_lines.append(heading)
        detail = " --- ".join(
            escape_latex(value) for value in (item.degree, item.field_of_study) if value
        )
        if detail:
            education_lines.append(rf"\textit{{{detail}}}\\")
        if item.description:
            education_lines.append(escape_latex(item.description) + r"\par")
    lines.extend(_section("Education", education_lines))

    work_lines: list[str] = []
    for item in draft.work_experience:
        heading_text = " --- ".join(
            escape_latex(value) for value in (item.title, item.company) if value
        )
        dates = _date_range(item.start_date, item.end_date)
        heading = rf"\textbf{{{heading_text}}}"
        if dates:
            heading += rf"\hfill {dates}"
        work_lines.append(heading)
        if item.highlights:
            work_lines.append(r"\begin{itemize}")
            work_lines.extend(rf"\item {escape_latex(value)}" for value in item.highlights)
            work_lines.append(r"\end{itemize}")
    lines.extend(_section("Experience", work_lines))

    project_lines: list[str] = []
    for item in draft.projects:
        heading = rf"\textbf{{{escape_latex(item.name)}}}"
        details = [item.role, ", ".join(item.technologies), item.url]
        details_text = " --- ".join(escape_latex(value) for value in details if value)
        if details_text:
            heading += rf" --- {details_text}"
        dates = _date_range(item.start_date, item.end_date)
        if dates:
            heading += rf"\hfill {dates}"
        project_lines.append(heading)
        if item.description:
            project_lines.append(escape_latex(item.description) + r"\par")
    lines.extend(_section("Projects", project_lines))

    if draft.skills:
        lines.extend(_section("Skills", [", ".join(escape_latex(skill) for skill in draft.skills)]))

    for section in draft.additional_sections:
        if not section.items:
            continue
        content = [r"\begin{itemize}"]
        content.extend(rf"\item {escape_latex(item)}" for item in section.items)
        content.append(r"\end{itemize}")
        lines.extend(_section(section.title, content))

    lines.extend(["", r"\end{document}", ""])
    return "\n".join(lines)
