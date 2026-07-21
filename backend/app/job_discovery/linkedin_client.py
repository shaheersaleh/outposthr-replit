from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Iterable

import httpx
from bs4 import BeautifulSoup, Tag

from .normalization import (
    canonical_job_url,
    clean_text,
    linkedin_job_id,
    parse_datetime,
    workplace_from_text,
)
from .schemas import LinkedInJob


class LinkedInFetchError(RuntimeError):
    pass


class LinkedInGuestClient:
    SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"

    def __init__(self, *, min_delay: float, max_delay: float, timeout: float = 20.0):
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._pace_lock = asyncio.Lock()
        self._last_request_started = 0.0
        self._client = httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            },
        )

    async def __aenter__(self) -> "LinkedInGuestClient":
        return self

    async def __aexit__(self, *_args) -> None:
        await self._client.aclose()

    async def _request(self, url: str, *, params: dict[str, str | int] | None = None) -> str:
        for attempt in range(3):
            await self._pace()
            try:
                response = await self._client.get(url, params=params)
            except httpx.HTTPError as error:
                if attempt == 2:
                    raise LinkedInFetchError(str(error)) from error
                await asyncio.sleep(2**attempt)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 2:
                    raise LinkedInFetchError(
                        f"LinkedIn returned HTTP {response.status_code}"
                    )
                retry_after = response.headers.get("retry-after")
                await asyncio.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt)
                continue
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as error:
                raise LinkedInFetchError(
                    f"LinkedIn returned HTTP {response.status_code}"
                ) from error
            return response.text
        raise LinkedInFetchError("LinkedIn request failed")

    async def _pace(self) -> None:
        if not self._max_delay:
            return
        async with self._pace_lock:
            target_delay = random.uniform(self._min_delay, self._max_delay)
            elapsed = time.monotonic() - self._last_request_started
            if elapsed < target_delay:
                await asyncio.sleep(target_delay - elapsed)
            self._last_request_started = time.monotonic()

    async def search(
        self,
        *,
        keyword: str,
        location: str | None,
        workplace: str = "unknown",
        start: int,
    ) -> list[LinkedInJob]:
        params: dict[str, str | int] = {"keywords": keyword, "start": start}
        if location:
            params["location"] = location
        workplace_filters = {"onsite": "1", "remote": "2", "hybrid": "3"}
        if workplace in workplace_filters:
            params["f_WT"] = workplace_filters[workplace]
        return self.parse_search_html(await self._request(self.SEARCH_URL, params=params))

    async def fetch_detail(self, job: LinkedInJob) -> LinkedInJob:
        html = await self._request(self.DETAIL_URL.format(job_id=job.external_id))
        soup = BeautifulSoup(html, "html.parser")
        description = formatted_description(
            soup.select_one(".show-more-less-html__markup")
            or soup.select_one(".description__text")
        )
        criteria = {
            clean_text(_text(item.select_one("h3"))): clean_text(_text(item.select_one("span")))
            for item in soup.select(".description__job-criteria-item")
        }
        employment = next(
            (value for key, value in criteria.items() if key and "employment" in key.casefold()),
            None,
        )
        application_link = soup.select_one("a.top-card-layout__cta")
        application_url = (
            application_link.get("href")
            if isinstance(application_link, Tag)
            else None
        )
        return job.model_copy(
            update={
                "description": description,
                "employment_type": employment,
                "application_url": application_url or job.application_url,
                "workplace": workplace_from_text(job.location_text, description),
                "raw_payload": {
                    **job.raw_payload,
                    "criteria": {key: value for key, value in criteria.items() if key and value},
                },
            }
        )

    @staticmethod
    def parse_search_html(html: str) -> list[LinkedInJob]:
        soup = BeautifulSoup(html, "html.parser")
        cards: Iterable[Tag] = soup.select("li") or soup.select(".base-card")
        jobs: list[LinkedInJob] = []
        seen: set[str] = set()
        for card in cards:
            link = card.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
            href = link.get("href") if isinstance(link, Tag) else None
            entity_urn = card.get("data-entity-urn")
            external_id = linkedin_job_id(str(entity_urn or ""), str(href or ""))
            title = clean_text(_text(card.select_one("h3.base-search-card__title, h3")))
            company = clean_text(_text(card.select_one("h4.base-search-card__subtitle, h4")))
            if not external_id or not href or not title or not company or external_id in seen:
                continue
            seen.add(external_id)
            location = clean_text(_text(card.select_one(".job-search-card__location")))
            time_element = card.select_one("time")
            posted_value = time_element.get("datetime") if isinstance(time_element, Tag) else None
            source_url = canonical_job_url(str(href))
            jobs.append(
                LinkedInJob(
                    externalId=external_id,
                    sourceUrl=source_url,
                    applicationUrl=source_url,
                    companyName=company,
                    title=title,
                    locationText=location,
                    workplace=workplace_from_text(location),
                    postedAt=parse_datetime(str(posted_value)) if posted_value else None,
                    rawPayload={"searchUrl": source_url},
                )
            )
        return jobs


def _text(element: Tag | None) -> str | None:
    return element.get_text(" ", strip=True) if element else None


def formatted_description(element: Tag | None) -> str | None:
    if element is None:
        return None
    fragment = BeautifulSoup(str(element), "html.parser")

    for heading in fragment.select("h1, h2, h3, h4, h5, h6"):
        text = clean_text(heading.get_text(" ", strip=True))
        heading.replace_with(f"\n## {text.rstrip(':')}\n\n" if text else "")
    for paragraph in fragment.select("p"):
        text = clean_text(paragraph.get_text(" ", strip=True))
        emphasis = paragraph.find(["strong", "b"], recursive=False)
        heading = clean_text(emphasis.get_text(" ", strip=True)) if emphasis else None
        if heading and _looks_like_heading(heading):
            remainder = text[len(heading):].lstrip(" :–—-") if text else ""
            value = f"\n## {heading.rstrip(':')}\n\n"
            if remainder:
                value += f"{remainder}\n\n"
            paragraph.replace_with(value)
        else:
            paragraph.replace_with(f"{text}\n\n" if text else "")
    for emphasis in fragment.select("strong, b"):
        text = clean_text(emphasis.get_text(" ", strip=True))
        if text and _looks_like_heading(text):
            emphasis.replace_with(f"\n## {text.rstrip(':')}\n\n")
        elif text:
            emphasis.replace_with(text)
        else:
            emphasis.decompose()
    for list_item in fragment.select("li"):
        text = clean_text(list_item.get_text(" ", strip=True))
        list_item.replace_with(f"• {text}\n" if text else "")
    for break_element in fragment.select("br"):
        break_element.replace_with("\n")

    lines: list[str] = []
    for raw_line in fragment.get_text().splitlines():
        line = clean_text(raw_line)
        if line:
            lines.append(line)
        elif lines and lines[-1] != "":
            lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) or None


def _looks_like_heading(value: str) -> bool:
    text = value.strip()
    return bool(text) and len(text) <= 90 and len(text.split()) <= 12
