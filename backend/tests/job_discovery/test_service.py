from __future__ import annotations

import unittest

from app.job_discovery.service import _should_stop_search_pages


class SearchPagingTests(unittest.TestCase):
    def test_keeps_scraping_until_baseline_pages_are_checked(self) -> None:
        self.assertFalse(
            _should_stop_search_pages(
                pages_scraped=2,
                baseline_pages=3,
                page_has_new_jobs=True,
                page_had_matching_jobs=True,
            )
        )

    def test_continues_past_baseline_when_page_has_no_new_jobs(self) -> None:
        self.assertFalse(
            _should_stop_search_pages(
                pages_scraped=3,
                baseline_pages=3,
                page_has_new_jobs=False,
                page_had_matching_jobs=True,
            )
        )

    def test_stops_after_baseline_once_a_new_job_page_is_found(self) -> None:
        self.assertTrue(
            _should_stop_search_pages(
                pages_scraped=4,
                baseline_pages=3,
                page_has_new_jobs=True,
                page_had_matching_jobs=True,
            )
        )

    def test_stops_after_baseline_when_no_matching_jobs_remain(self) -> None:
        self.assertTrue(
            _should_stop_search_pages(
                pages_scraped=3,
                baseline_pages=3,
                page_has_new_jobs=False,
                page_had_matching_jobs=False,
            )
        )


if __name__ == "__main__":
    unittest.main()
