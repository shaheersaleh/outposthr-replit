from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit


JOB_ID_PATTERN = re.compile(r"(?:currentJobId=|/jobs/view/(?:[^/?]*-)?|urn:li:jobPosting:)(\d+)")
PROFILE_KEYWORD_EXPANSIONS = {
    "ase": "Associate Software Engineer",
    "sde": "Software Development Engineer",
    "swe": "Software Engineer",
}
SOFTWARE_TITLE_SIGNALS = (
    "software",
    "developer",
    "backend",
    "back-end",
    "frontend",
    "front-end",
    "full stack",
    "full-stack",
    "web engineer",
    "mobile engineer",
    "ios engineer",
    "android engineer",
    "platform engineer",
    "product engineer",
    "devops",
    "site reliability",
    "data engineer",
    "machine learning engineer",
    "ai engineer",
    "cloud engineer",
)
GENERIC_ROLE_WORDS = {
    "associate", "assistant", "engineer", "engineering", "junior", "jr", "lead",
    "manager", "senior", "sr", "specialist",
}


def clean_text(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def canonical_job_url(value: str) -> str:
    parts = urlsplit(value)
    path = parts.path.rstrip("/")
    return urlunsplit(("https", "www.linkedin.com", path, "", ""))


def linkedin_job_id(*values: str | None) -> str | None:
    for value in values:
        if value and (match := JOB_ID_PATTERN.search(value)):
            return match.group(1)
    return None


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def workplace_from_text(*values: str | None) -> str:
    text = " ".join(value or "" for value in values).casefold()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    if "on-site" in text or "onsite" in text:
        return "onsite"
    return "unknown"


def split_search_locations(values: list[str], *, limit: int = 2) -> tuple[list[str], str]:
    geographic: dict[str, str] = {}
    workplace = "unknown"
    workplace_values = {
        "remote": "remote",
        "hybrid": "hybrid",
        "on-site": "onsite",
        "on site": "onsite",
        "onsite": "onsite",
    }
    for value in values:
        cleaned = clean_text(value)
        if not cleaned:
            continue
        mode = workplace_values.get(cleaned.casefold())
        if mode:
            workplace = mode
        else:
            geographic.setdefault(cleaned.casefold(), cleaned)
    return list(geographic.values())[:limit], workplace


def expand_profile_keyword(value: str) -> str:
    cleaned = clean_text(value) or ""
    return PROFILE_KEYWORD_EXPANSIONS.get(cleaned.casefold(), cleaned)


def job_title_matches_keyword(title: str, keyword: str) -> bool:
    normalized_title = (clean_text(title) or "").casefold()
    normalized_keyword = (clean_text(keyword) or "").casefold()
    if not normalized_title or not normalized_keyword:
        return False
    if normalized_keyword in normalized_title:
        return True
    if "software" in normalized_keyword or "developer" in normalized_keyword:
        return any(signal in normalized_title for signal in SOFTWARE_TITLE_SIGNALS)
    keyword_tokens = {
        token
        for token in re.findall(r"[a-z0-9+#.]+", normalized_keyword)
        if len(token) > 2 and token not in GENERIC_ROLE_WORDS
    }
    if not keyword_tokens:
        return False
    title_tokens = set(re.findall(r"[a-z0-9+#.]+", normalized_title))
    return bool(keyword_tokens & title_tokens)
