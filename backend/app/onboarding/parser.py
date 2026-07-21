from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterable

from pypdf import PdfReader

from .schemas import (
    ContactInfoDraft,
    AdditionalSectionDraft,
    EducationDraft,
    ProfileDraft,
    ProjectDraft,
    WorkExperienceDraft,
)


EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.I)
LETTER_SPACED_EMAIL_RE = re.compile(
    r"(?<![A-Za-z])[A-Za-z][A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.I,
)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s|]+", re.I)
DATE_RANGE_RE = re.compile(
    r"(?P<start>(?:19|20)\d{2}|[A-Z][a-z]{2,8}\s+(?:19|20)\d{2})\s*"
    r"(?:-|\u2013|\u2014|to)\s*"
    r"(?P<end>present|current|(?:19|20)\d{2}|[A-Z][a-z]{2,8}\s+(?:19|20)\d{2})",
    re.I,
)
SECTION_ALIASES = {
    "summary": {
        "summary",
        "profile",
        "professional profile",
        "professional summary",
        "career summary",
        "about me",
    },
    "education": {
        "education",
        "academic background",
        "academic qualifications",
        "qualifications",
    },
    "work": {
        "experience",
        "work experience",
        "employment",
        "employment history",
        "professional experience",
        "professional background",
    },
    "projects": {
        "projects",
        "personal projects",
        "selected projects",
        "academic projects",
        "key projects",
    },
    "skills": {
        "skills",
        "technical skills",
        "core competencies",
        "technologies",
        "skills and technologies",
    },
    "awards": {
        "awards",
        "awards certifications",
        "awards and certifications",
        "awards honors",
        "honors and awards",
        "achievements",
    },
    "certifications": {"certifications", "certificates", "professional certifications"},
    "leadership": {
        "leadership",
        "leadership community",
        "leadership and community",
        "leadership activities",
        "extracurricular activities",
    },
    "volunteering": {"volunteering", "volunteer experience", "community service"},
    "publications": {"publications", "research publications", "research"},
}
ADDITIONAL_SECTION_TITLES = {
    "awards": "Awards & Certifications",
    "certifications": "Certifications",
    "leadership": "Leadership & Community",
    "volunteering": "Volunteering",
    "publications": "Publications",
}
DEGREE_RE = re.compile(
    r"\b(?:bachelor|master|doctor|ph\.?d|b\.?s\.?|b\.?sc|b\.?a\.?|m\.?s\.?|m\.?sc|m\.?a\.?|mba|associate|diploma)\b",
    re.I,
)
INSTITUTION_RE = re.compile(
    r"\b(?:university|college|institute|school|academy|polytechnic)\b", re.I
)
SKILL_LABEL_RE = re.compile(
    r"^(?:languages|frameworks|libraries|tools|technologies|databases|platforms|concepts)\s*:\s*",
    re.I,
)
PROJECT_TECH_RE = re.compile(
    r"^(?:technologies|technology|tech stack|stack|tools)\s*:\s*", re.I
)
TECHNOLOGY_TERM_RE = re.compile(
    r"\b(?:html|css|sass|tailwind|bootstrap|javascript|typescript|python|java|kotlin|swift|"
    r"react|angular|vue|svelte|next\.?js|node\.?js|express|django|flask|fastapi|"
    r"sql|mysql|postgres(?:ql)?|mongodb?|redis|firebase|supabase|docker|kubernetes|"
    r"aws|azure|gcp|api|git|github|figma|excel|power\s*bi|tableau|sap)\b",
    re.I,
)
BULLET_RE = re.compile(r"^\s*[\u2022\u00b7\u25aa\u25e6*-]\s+")
LETTER_SPACED_RE = re.compile(r"(?:^|\s)(?:[^\s]\s+){3,}[^\s](?:$|\s)")


@dataclass(frozen=True)
class PdfTextExtraction:
    text: str
    method: str
    quality: float


def _pypdf_text(content: bytes) -> tuple[str, int]:
    reader = PdfReader(BytesIO(content))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:  # pragma: no cover - pypdf exception types vary
            raise ValueError("Password-protected PDFs are not supported") from exc
    return "\n".join(page.extract_text() or "" for page in reader.pages), len(reader.pages)


def _pdftotext_text(content: bytes) -> str:
    executable = shutil.which("pdftotext")
    if not executable:
        return ""
    with TemporaryDirectory(prefix="outpost-pdf-text-") as directory:
        pdf_path = Path(directory) / "resume.pdf"
        pdf_path.write_bytes(content)
        completed = subprocess.run(
            [executable, "-layout", "-nopgbrk", "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True,
            check=False,
            timeout=30,
        )
    if completed.returncode != 0:
        return ""
    return completed.stdout.decode("utf-8", errors="replace")


def _ocr_text(content: bytes, page_count: int) -> str:
    renderer = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not renderer or not tesseract or page_count > 10:
        return ""
    with TemporaryDirectory(prefix="outpost-pdf-ocr-") as directory:
        root = Path(directory)
        pdf_path = root / "resume.pdf"
        image_prefix = root / "page"
        pdf_path.write_bytes(content)
        rendered = subprocess.run(
            [
                renderer,
                "-png",
                "-r",
                "240",
                "-f",
                "1",
                "-l",
                str(page_count),
                str(pdf_path),
                str(image_prefix),
            ],
            capture_output=True,
            check=False,
            timeout=60,
        )
        if rendered.returncode != 0:
            return ""
        pages: list[str] = []
        for image_path in sorted(root.glob("page-*.png")):
            recognized = subprocess.run(
                [tesseract, str(image_path), "stdout", "-l", "eng", "--psm", "3"],
                capture_output=True,
                check=False,
                timeout=45,
            )
            if recognized.returncode == 0:
                pages.append(recognized.stdout.decode("utf-8", errors="replace"))
        return "\n".join(pages)


def _text_quality(text: str) -> float:
    stripped = text.strip()
    if not stripped:
        return 0.0
    printable = sum(character.isprintable() or character.isspace() for character in stripped)
    alpha_count = sum(character.isalpha() for character in stripped)
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.\-/]*", stripped)
    if alpha_count < 40 or not words:
        return 0.1
    expected_words = max(1.0, alpha_count / 7.5)
    word_density = min(1.0, len(words) / expected_words)
    single_ratio = sum(len(word) == 1 for word in words) / len(words)
    long_ratio = sum(len(word) > 24 for word in words) / len(words)
    section_hits = sum(
        1 for line in stripped.splitlines() if _section_name(line) is not None
    )
    line_count = sum(bool(line.strip()) for line in stripped.splitlines())
    contact_signal = bool(EMAIL_RE.search(stripped) or PHONE_RE.search(stripped))
    score = (
        0.30 * (printable / len(stripped))
        + 0.32 * word_density
        + 0.18 * min(1.0, section_hits / 3)
        + 0.12 * min(1.0, line_count / 12)
        + 0.08 * float(contact_signal)
    )
    score -= min(0.18, single_ratio * 0.8)
    score -= min(0.18, long_ratio * 1.5)
    score -= min(0.15, stripped.count("\ufffd") / 10)
    return max(0.0, min(1.0, score))


def extract_pdf_text_result(content: bytes) -> PdfTextExtraction:
    pypdf_text, page_count = _pypdf_text(content)
    candidates = [
        PdfTextExtraction(pypdf_text, "pypdf", _text_quality(pypdf_text)),
    ]
    try:
        layout_text = _pdftotext_text(content)
    except (OSError, subprocess.SubprocessError):
        layout_text = ""
    if layout_text.strip():
        candidates.append(
            PdfTextExtraction(layout_text, "pdftotext-layout", _text_quality(layout_text))
        )
    best = max(candidates, key=lambda candidate: candidate.quality)
    layout_candidate = next(
        (candidate for candidate in candidates if candidate.method == "pdftotext-layout"),
        None,
    )
    # Coordinate-aware text generally preserves columns and word boundaries
    # better than the PDF content-stream order. Prefer it when its measured
    # quality is effectively tied with the native library extraction.
    if layout_candidate and layout_candidate.quality >= best.quality - 0.02:
        best = layout_candidate
    if best.quality < 0.86:
        try:
            recognized_text = _ocr_text(content, page_count)
        except (OSError, subprocess.SubprocessError):
            recognized_text = ""
        if recognized_text.strip():
            recognized = PdfTextExtraction(
                recognized_text, "tesseract-ocr", _text_quality(recognized_text)
            )
            if recognized.quality > best.quality + 0.02:
                best = recognized
    if not best.text.strip():
        raise ValueError("The PDF does not contain readable text")
    return best


def extract_pdf_text(content: bytes) -> str:
    return extract_pdf_text_result(content).text


def _clean_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue
        is_bullet = bool(BULLET_RE.match(raw_line))
        line = BULLET_RE.sub("", raw_line)
        if LETTER_SPACED_RE.search(line):
            words = re.split(r"\s{2,}", line.strip())
            line = " ".join("".join(word.split()) for word in words)
        line = re.sub(r"\s+", " ", line).strip(" \t|")
        if line:
            lines.append(f"\u2022 {line}" if is_bullet else line)
    return lines


def _without_bullet(line: str) -> str:
    return line.removeprefix("\u2022 ").strip()


def _section_name(line: str) -> str | None:
    normalized = re.sub(r"[^a-z ]", "", _without_bullet(line).casefold()).strip()
    for name, aliases in SECTION_ALIASES.items():
        if normalized in aliases or normalized.replace(" ", "") in {
            alias.replace(" ", "") for alias in aliases
        }:
            return name
    return None


def _sections(lines: list[str]) -> dict[str, list[str]]:
    result = {"header": []}
    current = "header"
    for line in lines:
        heading = _section_name(line)
        if heading:
            current = heading
            result.setdefault(current, [])
        else:
            result.setdefault(current, []).append(line)
    return result


def _date_range(lines: Iterable[str]) -> tuple[str | None, str | None]:
    for line in lines:
        match = DATE_RANGE_RE.search(line)
        if match:
            return match.group("start"), match.group("end")
    return None, None


def _contact(lines: list[str]) -> ContactInfoDraft:
    cleaned_lines = [_without_bullet(line) for line in lines]
    joined = " | ".join(cleaned_lines[:20])
    email_match = LETTER_SPACED_EMAIL_RE.search(joined) or EMAIL_RE.search(joined)
    phone_match = PHONE_RE.search(joined)
    urls = [match.group(0).rstrip(".,;)") for match in URL_RE.finditer(joined)]
    linkedin = next((url for url in urls if "linkedin.com" in url.casefold()), None)
    website = next((url for url in urls if "linkedin.com" not in url.casefold()), None)
    full_name = None
    for line in cleaned_lines[:8]:
        if (
            not EMAIL_RE.search(line)
            and not PHONE_RE.search(line)
            and not URL_RE.search(line)
            and 1 < len(line.split()) <= 6
            and len(line) <= 100
            and _section_name(line) is None
        ):
            full_name = line
            break
    return ContactInfoDraft(
        full_name=full_name,
        email=email_match.group(0) if email_match else None,
        phone=phone_match.group(0) if phone_match else None,
        linkedin_url=linkedin,
        website_url=website,
    )


def _education(lines: list[str]) -> list[EducationDraft]:
    if not lines:
        return []
    entries: list[EducationDraft] = []
    dated_institutions = [
        line
        for line in lines
        if INSTITUTION_RE.search(line) and DATE_RANGE_RE.search(line)
    ]
    if dated_institutions:
        first_index = lines.index(dated_institutions[0])
        degree_candidates = [
            _without_bullet(line)
            for line in lines[:first_index]
            if len(_without_bullet(line).split()) <= 12
            and not _without_bullet(line).endswith(".")
        ]
        for index, line in enumerate(dated_institutions):
            start_date, end_date = _date_range([line])
            institution = DATE_RANGE_RE.sub("", _without_bullet(line)).strip(" |,-\u2013\u2014")
            entries.append(
                EducationDraft(
                    institution=institution,
                    degree=degree_candidates[index] if index < len(degree_candidates) else None,
                    start_date=start_date,
                    end_date=end_date,
                )
            )
        return entries
    institution_indexes = [
        index for index, line in enumerate(lines) if INSTITUTION_RE.search(line)
    ]
    if not institution_indexes:
        institution_indexes = [0]
    for position, start in enumerate(institution_indexes):
        end = (
            institution_indexes[position + 1]
            if position + 1 < len(institution_indexes)
            else len(lines)
        )
        block = lines[start:end]
        institution = _without_bullet(block[0])
        degree = next(
            (_without_bullet(line) for line in block if DEGREE_RE.search(line)), None
        )
        start_date, end_date = _date_range(block)
        description_lines = [
            _without_bullet(line)
            for line in block[1:]
            if _without_bullet(line) != degree and not DATE_RANGE_RE.search(line)
        ]
        entries.append(
            EducationDraft(
                institution=institution,
                degree=degree,
                start_date=start_date,
                end_date=end_date,
                description="\n".join(description_lines) or None,
            )
        )
    return entries


def _work(lines: list[str]) -> list[WorkExperienceDraft]:
    if not lines:
        return []
    date_indexes = [
        index for index, line in enumerate(lines) if DATE_RANGE_RE.search(line)
    ]
    if not date_indexes:
        return [
            WorkExperienceDraft(
                company=_without_bullet(lines[0]),
                highlights=[_without_bullet(line) for line in lines[1:]],
            )
        ]
    entries: list[WorkExperienceDraft] = []
    if date_indexes and date_indexes == list(range(date_indexes[0], len(lines))):
        title_candidates = [
            _without_bullet(line)
            for line in lines[: date_indexes[0]]
            if len(_without_bullet(line).split()) <= 12
            and not _without_bullet(line).endswith(".")
        ]
        for position, date_index in enumerate(date_indexes):
            line = _without_bullet(lines[date_index])
            start_date, end_date = _date_range([line])
            company = DATE_RANGE_RE.sub("", line).strip(" |,-\u2013\u2014")
            entries.append(
                WorkExperienceDraft(
                    company=company or "Unspecified employer",
                    title=title_candidates[position]
                    if position < len(title_candidates)
                    else None,
                    start_date=start_date,
                    end_date=end_date,
                )
            )
        return entries
    starts = list(dict.fromkeys(max(0, index - 2) for index in date_indexes))
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        block = lines[start:end]
        date_line_index = next(
            index for index, line in enumerate(block) if DATE_RANGE_RE.search(line)
        )
        start_date, end_date = _date_range(block)
        heading = [_without_bullet(line) for line in block[:date_line_index]]
        title = heading[0] if len(heading) > 1 else None
        company = (
            heading[-1]
            if heading
            else DATE_RANGE_RE.sub("", block[date_line_index]).strip(" ,-\u2013\u2014")
        )
        if not company:
            company = "Unspecified employer"
        highlights = [
            _without_bullet(line)
            for line in block[date_line_index + 1 :]
            if not DATE_RANGE_RE.search(line)
        ]
        entries.append(
            WorkExperienceDraft(
                company=company,
                title=title,
                start_date=start_date,
                end_date=end_date,
                highlights=highlights,
            )
        )
    return entries


def _project_blocks(lines: list[str]) -> list[list[str]]:
    technology_indexes = [
        index
        for index, line in enumerate(lines)
        if index > 0
        and not PROJECT_TECH_RE.match(_without_bullet(line))
        and _looks_like_technology_list(_without_bullet(line))
    ]
    title_indexes = list(
        dict.fromkeys(max(0, technology_index - 1) for technology_index in technology_indexes)
    )
    if title_indexes:
        return [
            lines[start : title_indexes[position + 1]]
            if position + 1 < len(title_indexes)
            else lines[start:]
            for position, start in enumerate(title_indexes)
        ]

    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        is_bullet = line.startswith("\u2022 ")
        cleaned = _without_bullet(line)
        if (
            current
            and not is_bullet
            and len(current) > 1
            and len(cleaned.split()) <= 14
            and not cleaned.endswith((".", ";"))
            and not PROJECT_TECH_RE.match(cleaned)
            and not DATE_RANGE_RE.fullmatch(cleaned)
            and not cleaned.casefold().startswith("role:")
            and not URL_RE.fullmatch(cleaned)
        ):
            blocks.append(current)
            current = []
        current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _looks_like_technology_list(line: str) -> bool:
    if PROJECT_TECH_RE.match(line):
        return True
    values = [part.strip() for part in re.split(r"[,;|]", line) if part.strip()]
    return (
        len(values) >= 2
        and len(line) <= 200
        and all(len(value.split()) <= 4 for value in values)
        and any(TECHNOLOGY_TERM_RE.search(value) for value in values)
    )


def _projects(lines: list[str]) -> list[ProjectDraft]:
    projects: list[ProjectDraft] = []
    for block in _project_blocks(lines):
        heading = _without_bullet(block[0])
        heading_parts = [
            part.strip() for part in re.split(r"\s+\|\s+", heading, maxsplit=1)
        ]
        name = DATE_RANGE_RE.sub("", heading_parts[0]).strip(" ,-\u2013\u2014")
        start_date, end_date = _date_range(block)
        url_match = next(
            (match for line in block if (match := URL_RE.search(line))), None
        )
        technologies: list[str] = []
        if len(heading_parts) > 1:
            technologies.extend(
                part.strip()
                for part in re.split(r"[,;]", heading_parts[1])
                if part.strip()
            )
        description_lines: list[str] = []
        role = None
        for raw_line in block[1:]:
            line = _without_bullet(raw_line)
            if DATE_RANGE_RE.fullmatch(line) or URL_RE.fullmatch(line):
                continue
            if PROJECT_TECH_RE.match(line):
                tech_line = PROJECT_TECH_RE.sub("", line)
                technologies.extend(
                    part.strip()
                    for part in re.split(r"[,;|]", tech_line)
                    if part.strip()
                )
                continue
            if _looks_like_technology_list(line):
                technologies.extend(
                    part.strip()
                    for part in re.split(r"[,;|]", line)
                    if part.strip()
                )
                continue
            if role is None and line.casefold().startswith("role:"):
                role = line.split(":", 1)[1].strip() or None
                continue
            description_lines.append(line)
        projects.append(
            ProjectDraft(
                name=name or "Untitled project",
                role=role,
                start_date=start_date,
                end_date=end_date,
                description=" ".join(description_lines) or None,
                technologies=technologies,
                url=url_match.group(0).rstrip(".,;)") if url_match else None,
            )
        )
    return projects


def _skills(lines: list[str]) -> list[str]:
    values: dict[str, str] = {}
    for line in lines:
        line = SKILL_LABEL_RE.sub("", _without_bullet(line))
        for item in re.split(r"[,;|\u2022\u00b7]", line):
            skill = item.strip(" .-\u2013\u2014")
            if skill and len(skill) <= 100 and len(skill.split()) <= 8:
                values.setdefault(skill.casefold(), skill)
    return list(values.values())


def _summary(lines: list[str]) -> str | None:
    value = " ".join(_without_bullet(line) for line in lines).strip()
    return value[:5_000] or None


def parse_resume_text(text: str) -> ProfileDraft:
    lines = _clean_lines(text)
    if not lines:
        raise ValueError("The resume does not contain readable text")
    sections = _sections(lines)
    additional_sections = [
        AdditionalSectionDraft(
            title=ADDITIONAL_SECTION_TITLES[name],
            items=[_without_bullet(line) for line in values],
        )
        for name, values in sections.items()
        if name in ADDITIONAL_SECTION_TITLES and values
    ]
    return ProfileDraft(
        summary=_summary(sections.get("summary", [])),
        contact_info=_contact(sections.get("header", lines)),
        education=_education(sections.get("education", [])),
        work_experience=_work(sections.get("work", [])),
        projects=_projects(sections.get("projects", [])),
        skills=_skills(sections.get("skills", [])),
        additional_sections=additional_sections,
    )
