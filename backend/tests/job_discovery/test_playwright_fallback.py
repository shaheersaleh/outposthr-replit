from __future__ import annotations

import unittest
from urllib.parse import quote

from app.job_discovery.playwright_fallback import PlaywrightDescriptionFallback


class PlaywrightFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_description_from_public_page_markup(self) -> None:
        html = "<div class='show-more-less-html__markup'>Build reliable Python services.</div>"
        url = f"data:text/html,{quote(html)}"

        async with PlaywrightDescriptionFallback(True) as fallback:
            description = await fallback.description(url)
            if description is None and not fallback.enabled:
                self.skipTest("Playwright Chromium is unavailable in this environment")

        self.assertEqual(description, "Build reliable Python services.")


if __name__ == "__main__":
    unittest.main()
