from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from app.job_discovery.linkedin_client import LinkedInGuestClient, formatted_description
from app.job_discovery.normalization import (
    canonical_job_url,
    expand_profile_keyword,
    job_title_matches_keyword,
    linkedin_job_id,
    split_search_locations,
)


SEARCH_HTML = """
<ul class="jobs-search__results-list">
  <li data-entity-urn="urn:li:jobPosting:4012345678">
    <a class="base-card__full-link"
       href="https://pk.linkedin.com/jobs/view/backend-engineer-at-acme-4012345678?trackingId=secret">
      Open job
    </a>
    <h3 class="base-search-card__title"> Backend Engineer </h3>
    <h4 class="base-search-card__subtitle"> Acme Labs </h4>
    <span class="job-search-card__location"> Lahore, Pakistan </span>
    <time datetime="2026-07-15">1 day ago</time>
  </li>
</ul>
"""


class LinkedInSearchParserTests(unittest.TestCase):
    def test_parses_public_search_card_and_strips_tracking_query(self) -> None:
        jobs = LinkedInGuestClient.parse_search_html(SEARCH_HTML)

        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.external_id, "4012345678")
        self.assertEqual(job.title, "Backend Engineer")
        self.assertEqual(job.company_name, "Acme Labs")
        self.assertEqual(job.location_text, "Lahore, Pakistan")
        self.assertNotIn("trackingId", job.source_url)
        self.assertEqual(job.posted_at.isoformat(), "2026-07-15T00:00:00+00:00")

    def test_skips_cards_without_stable_id_or_required_fields(self) -> None:
        jobs = LinkedInGuestClient.parse_search_html(
            "<li><a href='https://linkedin.com/jobs/view/no-id'>Job</a><h3>Title</h3></li>"
        )
        self.assertEqual(jobs, [])

    def test_extracts_ids_and_canonicalizes_urls(self) -> None:
        self.assertEqual(
            linkedin_job_id("urn:li:jobPosting:123456"), "123456"
        )

    def test_separates_workplace_mode_from_geographic_location(self) -> None:
        locations, workplace = split_search_locations(["Remote", "Lahore"])

        self.assertEqual(locations, ["Lahore"])
        self.assertEqual(workplace, "remote")
        self.assertEqual(
            canonical_job_url(
                "https://pk.linkedin.com/jobs/view/example-123456/?refId=abc"
            ),
            "https://www.linkedin.com/jobs/view/example-123456",
        )

    def test_expands_ambiguous_profile_acronym(self) -> None:
        self.assertEqual(expand_profile_keyword("ASE"), "Associate Software Engineer")

    def test_filters_unrelated_titles_from_software_search(self) -> None:
        accepted = [
            "Senior Software Engineer I - Backend",
            "Software Developer",
            "RUST Backend Engineer",
            "AI Product Engineer",
        ]
        rejected = [
            "Senior Car Technician/Supervisor",
            "Security Engineer",
            "Service Engineer",
            "Engineer Reliability",
        ]

        for title in accepted:
            self.assertTrue(job_title_matches_keyword(title, "Software Engineer"), title)
        for title in rejected:
            self.assertFalse(job_title_matches_keyword(title, "Software Engineer"), title)

    def test_preserves_description_paragraphs_and_bullets(self) -> None:
        soup = BeautifulSoup(
            """
            <div class="show-more-less-html__markup">
              <p>Build reliable Python services.</p>
              <p><strong>What you will do:</strong></p>
              <ul><li>Design APIs</li><li>Review code</li></ul>
            </div>
            """,
            "html.parser",
        )

        description = formatted_description(
            soup.select_one(".show-more-less-html__markup")
        )

        self.assertEqual(
            description,
            "Build reliable Python services.\n\n## What you will do\n\n• Design APIs\n• Review code",
        )

    def test_recognizes_linkedin_strong_section_titles(self) -> None:
        soup = BeautifulSoup(
            """
            <div class="show-more-less-html__markup">
              <strong>About the role</strong><br>
              Work with the platform team.<br><br>
              <strong>Requirements:</strong>
              <ul><li>Python experience</li></ul>
            </div>
            """,
            "html.parser",
        )

        description = formatted_description(
            soup.select_one(".show-more-less-html__markup")
        )

        self.assertEqual(
            description,
            "## About the role\n\nWork with the platform team.\n\n## Requirements\n\n• Python experience",
        )


class LinkedInSearchRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_geographic_location_and_remote_workplace_filter(self) -> None:
        client = LinkedInGuestClient(min_delay=0, max_delay=0)
        captured = {}

        async def fake_request(url, *, params=None):
            captured.update(params or {})
            return ""

        client._request = fake_request
        try:
            await client.search(
                keyword="Software Engineer",
                location="Lahore",
                workplace="remote",
                start=0,
            )
        finally:
            await client._client.aclose()

        self.assertEqual(captured["location"], "Lahore")
        self.assertEqual(captured["f_WT"], "2")


if __name__ == "__main__":
    unittest.main()
