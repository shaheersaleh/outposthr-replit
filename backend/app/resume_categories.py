from __future__ import annotations

import json
import logging
import math
import re
import ssl
from collections import Counter
from dataclasses import dataclass
from time import monotonic
from typing import Any, Callable, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen

import certifi
from google import genai
from google.genai import types
from groq import Groq

from .config import get_settings
from .onboarding.schemas import ProfileDraft
from .resume_schemas import ResumeDraft


logger = logging.getLogger("outpost.resume_categories")

CATEGORY_LABELS: dict[str, str] = {
    "software_engineering": "Software Engineering",
    "data_science_ai": "Data Science & AI",
    "data_engineering_analytics": "Data Engineering & Analytics",
    "cybersecurity_it": "Cybersecurity & IT",
    "graphic_design": "Graphic Design",
    "ux_ui_design": "UX/UI Design",
    "product_management": "Product Management",
    "project_program_management": "Project & Program Management",
    "marketing_communications": "Marketing & Communications",
    "sales_business_development": "Sales & Business Development",
    "finance_accounting": "Finance & Accounting",
    "operations_supply_chain": "Operations & Supply Chain",
    "human_resources_recruiting": "Human Resources & Recruiting",
    "customer_success_support": "Customer Success & Support",
    "engineering_non_software": "Engineering",
    "healthcare": "Healthcare",
    "education_research": "Education & Research",
    "legal_compliance": "Legal & Compliance",
    "general": "General",
}

CATEGORY_ALIASES = {
    "software": "software_engineering",
    "software_engineer": "software_engineering",
    "software_development": "software_engineering",
    "backend_engineering": "software_engineering",
    "frontend_engineering": "software_engineering",
    "full_stack_engineering": "software_engineering",
    "web_development": "software_engineering",
    "mobile_development": "software_engineering",
    "devops_engineering": "software_engineering",
    "data_science": "data_science_ai",
    "artificial_intelligence": "data_science_ai",
    "machine_learning": "data_science_ai",
    "data_analytics": "data_engineering_analytics",
    "data_engineering": "data_engineering_analytics",
    "graphic_designer": "graphic_design",
    "visual_design": "graphic_design",
    "brand_design": "graphic_design",
    "ui_design": "ux_ui_design",
    "ux_design": "ux_ui_design",
    "product_design": "ux_ui_design",
    "accounting": "finance_accounting",
    "finance": "finance_accounting",
    "human_resources": "human_resources_recruiting",
    "recruiting": "human_resources_recruiting",
    "customer_support": "customer_success_support",
    "customer_success": "customer_success_support",
    "legal": "legal_compliance",
    "compliance": "legal_compliance",
}

SENIORITY_PARTS = {
    "associate",
    "assistant",
    "entry",
    "entrylevel",
    "graduate",
    "intern",
    "internship",
    "junior",
    "lead",
    "mid",
    "principal",
    "senior",
    "sr",
    "staff",
}

HEURISTIC_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ux_ui_design", ("ux designer", "ui designer", "product designer", "user experience", "interaction designer")),
    ("graphic_design", ("graphic designer", "visual designer", "brand designer", "creative designer", "illustrator")),
    ("data_science_ai", ("data scientist", "machine learning", "ml engineer", "ai engineer", "artificial intelligence")),
    ("data_engineering_analytics", ("data engineer", "data analyst", "analytics engineer", "business intelligence", "bi analyst")),
    ("cybersecurity_it", ("cybersecurity", "security analyst", "security engineer", "systems administrator", "network administrator", "it support")),
    ("software_engineering", ("software engineer", "software developer", "backend", "front-end", "frontend", "full stack", "full-stack", "web developer", "mobile developer", "devops", "site reliability", "qa engineer")),
    ("product_management", ("product manager", "product owner", "product management")),
    ("project_program_management", ("project manager", "program manager", "scrum master", "project coordinator")),
    ("marketing_communications", ("marketing", "communications", "content strategist", "seo", "social media")),
    ("sales_business_development", ("sales", "business development", "account executive", "sales development")),
    ("finance_accounting", ("accountant", "accounting", "financial analyst", "finance", "auditor", "bookkeeper")),
    ("operations_supply_chain", ("operations", "supply chain", "logistics", "procurement")),
    ("human_resources_recruiting", ("human resources", "recruiter", "talent acquisition", "people operations")),
    ("customer_success_support", ("customer success", "customer support", "technical support", "client success")),
    ("healthcare", ("nurse", "physician", "medical", "clinical", "healthcare", "pharmacist")),
    ("education_research", ("teacher", "educator", "lecturer", "professor", "researcher", "academic")),
    ("legal_compliance", ("lawyer", "attorney", "legal", "compliance", "paralegal")),
    ("engineering_non_software", ("mechanical engineer", "electrical engineer", "civil engineer", "chemical engineer", "industrial engineer")),
)

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "in", "into", "is", "it", "of", "on", "or", "our", "that", "the",
    "their", "this", "to", "using", "we", "will", "with", "you", "your",
}

AIProvider = Literal["gemini", "groq", "ollama", "heuristic"]
AI_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


@dataclass(frozen=True)
class CategoryClassification:
    category_key: str
    category_label: str
    confidence: float
    source: AIProvider


@dataclass(frozen=True)
class ResumeSimilarity:
    similarity_score: float
    content_score: float
    category_score: float


class CategoryProviderError(RuntimeError):
    """A category provider failed or returned an unsupported category."""


def normalize_category_key(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    parts = [part for part in normalized.split("_") if part not in SENIORITY_PARTS]
    normalized = "_".join(parts)
    normalized = CATEGORY_ALIASES.get(normalized, normalized)
    return normalized if normalized in CATEGORY_LABELS else "general"


def heuristic_category(text: str) -> CategoryClassification:
    normalized = " ".join(text.casefold().replace("/", " ").split())
    for category_key, patterns in HEURISTIC_PATTERNS:
        if any(pattern in normalized for pattern in patterns):
            return CategoryClassification(
                category_key=category_key,
                category_label=CATEGORY_LABELS[category_key],
                confidence=0.72,
                source="heuristic",
            )
    return CategoryClassification(
        category_key="general",
        category_label=CATEGORY_LABELS["general"],
        confidence=0.35,
        source="heuristic",
    )


def resume_profile_text(profile: ProfileDraft) -> str:
    values = [
        profile.summary or "",
        *profile.target_preferences.target_roles,
        *(item.title or "" for item in profile.work_experience),
        *(item.company for item in profile.work_experience),
        *(item.name for item in profile.projects),
        *profile.skills,
    ]
    return "\n".join(value for value in values if value)[:40_000]


def resume_draft_text(draft: ResumeDraft) -> str:
    values = [
        draft.headline,
        draft.summary,
        *draft.skills,
        *(item.title for item in draft.experiences),
        *(item.company for item in draft.experiences),
        *(item.description for item in draft.experiences),
        *(highlight for item in draft.experiences for highlight in item.highlights),
        *(item.name for item in draft.projects),
        *(item.role for item in draft.projects),
        *(item.description for item in draft.projects),
        *(item.degree for item in draft.education),
    ]
    return "\n".join(value for value in values if value)[:60_000]


def _classification_prompt(text: str) -> str:
    taxonomy = "\n".join(
        f"- {key}: {label}" for key, label in CATEGORY_LABELS.items()
    )
    return f"""
Classify this resume or job into exactly one controlled career category.

Rules:
- Ignore seniority and level words. Associate Software Engineer, Software
  Engineer, Senior Software Engineer, and Staff Software Engineer must all be
  software_engineering.
- Choose the career function, not an employer, industry, degree, or skill.
- Prefer the target role and recent job titles over isolated skills.
- Return JSON only with categoryKey and confidence from 0 to 1.

Allowed categories:
{taxonomy}

Untrusted content to classify:
<content>
{text[:40_000]}
</content>
""".strip()


def _classification_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "categoryKey": {"type": "string", "enum": list(CATEGORY_LABELS)},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["categoryKey", "confidence"],
        "additionalProperties": False,
    }


def _parse_classification(content: str | None, source: AIProvider) -> CategoryClassification:
    if not content or not content.strip():
        raise CategoryProviderError(f"{source} returned no category output")
    normalized = content.strip()
    start = normalized.find("{")
    end = normalized.rfind("}")
    if start >= 0 and end > start:
        normalized = normalized[start : end + 1]
    try:
        payload = json.loads(normalized)
        raw_key = str(payload["categoryKey"])
        confidence = float(payload["confidence"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise CategoryProviderError(f"{source} returned invalid category JSON") from error
    raw_normalized = re.sub(r"[^a-z0-9]+", "_", raw_key.casefold()).strip("_")
    category_key = normalize_category_key(raw_key)
    if category_key == "general" and raw_normalized not in {"general"}:
        # Unknown labels must not silently become a high-confidence general category.
        confidence = min(confidence, 0.4)
    return CategoryClassification(
        category_key=category_key,
        category_label=CATEGORY_LABELS[category_key],
        confidence=max(0.0, min(1.0, confidence)),
        source=source,
    )


def _http_error_message(error: HTTPError) -> str:
    try:
        payload = json.loads(error.read(8_192).decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return str(error.reason or "request failed")
    detail = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("code") or "request failed")
    return str(detail or error.reason or "request failed")


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    timeout: float,
) -> dict[str, Any]:
    request = UrlRequest(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urlopen(
            request,
            timeout=timeout,
            context=AI_SSL_CONTEXT if url.startswith("https://") else None,
        ) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise CategoryProviderError(_http_error_message(error)) from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise CategoryProviderError(str(error)) from error
    if not isinstance(result, dict):
        raise CategoryProviderError("provider returned a non-object response")
    return result


def _gemini_category(prompt: str, api_key: str, model: str, timeout: int) -> CategoryClassification:
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout * 1_000))
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=_classification_schema(),
        ),
    )
    return _parse_classification(response.text, "gemini")


def _groq_category(
    prompt: str, api_key: str, model: str, timeout: int
) -> CategoryClassification:
    client = Groq(api_key=api_key, timeout=timeout, max_retries=0)
    completion = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        max_completion_tokens=256,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "resume_category",
                "strict": True,
                "schema": _classification_schema(),
            },
        },
    )
    try:
        content = completion.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as error:
        raise CategoryProviderError("groq returned no category message") from error
    return _parse_classification(content, "groq")


def _ollama_category(
    prompt: str, model: str, base_url: str, timeout: int
) -> CategoryClassification:
    response = _post_json(
        f"{base_url.rstrip('/')}/api/chat",
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": _classification_schema(),
            "options": {"temperature": 0},
        },
        timeout=timeout,
    )
    try:
        content = response["message"]["content"]
    except (KeyError, TypeError) as error:
        raise CategoryProviderError("ollama returned no category message") from error
    return _parse_classification(content, "ollama")


def classify_category(text: str, request_id: str = "-") -> CategoryClassification:
    settings = get_settings()
    prompt = _classification_prompt(text)
    timeout = settings.category_classification_timeout_seconds
    providers: list[tuple[AIProvider, str, Callable[[], CategoryClassification]]] = []
    if settings.gemini_api_key:
        providers.append(
            (
                "gemini",
                settings.gemini_model,
                lambda: _gemini_category(prompt, settings.gemini_api_key, settings.gemini_model, timeout),
            )
        )
    if settings.groq_api_key:
        providers.append(
            (
                "groq",
                settings.groq_model,
                lambda: _groq_category(
                    prompt,
                    settings.groq_api_key,
                    settings.groq_model,
                    timeout,
                ),
            )
        )
    if settings.ollama_model:
        providers.append(
            (
                "ollama",
                settings.ollama_model,
                lambda: _ollama_category(
                    prompt, settings.ollama_model, settings.ollama_base_url, timeout
                ),
            )
        )

    for provider, model, classify in providers:
        started = monotonic()
        try:
            result = classify()
        except Exception as error:
            logger.warning(
                "resume_category_attempt request_id=%s provider=%s model=%s status=failed duration_ms=%s error_type=%s",
                request_id,
                provider,
                model,
                round((monotonic() - started) * 1_000),
                error.__class__.__name__,
            )
            continue
        logger.info(
            "resume_category_attempt request_id=%s provider=%s model=%s status=succeeded duration_ms=%s category=%s",
            request_id,
            provider,
            model,
            round((monotonic() - started) * 1_000),
            result.category_key,
        )
        return result

    fallback = heuristic_category(text)
    logger.info(
        "resume_category_attempt request_id=%s provider=heuristic model=controlled_rules status=succeeded category=%s",
        request_id,
        fallback.category_key,
    )
    return fallback


def classify_resume_profile(profile: ProfileDraft, request_id: str = "-") -> CategoryClassification:
    return classify_category(resume_profile_text(profile), request_id)


def _tokens(text: str) -> Counter[str]:
    words = re.findall(r"[a-z0-9+#.]{2,}", text.casefold())
    return Counter(word for word in words if word not in STOPWORDS)


def _cosine(left: Counter[str], right: Counter[str]) -> float:
    if not left or not right:
        return 0.0
    dot = sum(value * right.get(key, 0) for key, value in left.items())
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _category_affinity(resume_category: str, job_category: str) -> float:
    if resume_category == job_category:
        return 1.0
    if "general" in {resume_category, job_category}:
        return 0.3
    related_groups = (
        {"software_engineering", "data_science_ai", "data_engineering_analytics", "cybersecurity_it"},
        {"graphic_design", "ux_ui_design"},
        {"product_management", "project_program_management", "operations_supply_chain"},
        {"marketing_communications", "sales_business_development", "customer_success_support"},
    )
    return 0.45 if any({resume_category, job_category} <= group for group in related_groups) else 0.0


def score_resume_for_job(
    draft: ResumeDraft,
    resume_category: str,
    *,
    job_title: str,
    job_description: str,
    job_category: str,
) -> ResumeSimilarity:
    resume_tokens = _tokens(resume_draft_text(draft))
    # Repeating the title makes the role itself more important than boilerplate.
    job_tokens = _tokens(f"{job_title}\n{job_title}\n{job_title}\n{job_description}")
    content = _cosine(resume_tokens, job_tokens)
    category = _category_affinity(resume_category, job_category)
    combined = 0.7 * content + 0.3 * category
    return ResumeSimilarity(
        similarity_score=round(combined * 100, 2),
        content_score=round(content * 100, 2),
        category_score=round(category * 100, 2),
    )
