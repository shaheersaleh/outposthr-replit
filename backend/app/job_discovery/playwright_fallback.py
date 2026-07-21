from __future__ import annotations

import logging

from .normalization import clean_text


logger = logging.getLogger("outpost.job_discovery.playwright")


class PlaywrightDescriptionFallback:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self._manager = None
        self._browser = None

    async def __aenter__(self) -> "PlaywrightDescriptionFallback":
        return self

    async def _ensure_browser(self) -> bool:
        if self._browser:
            return True
        if not self.enabled:
            return False
        try:
            from playwright.async_api import async_playwright

            self._manager = await async_playwright().start()
            self._browser = await self._manager.chromium.launch(headless=True)
        except Exception:
            logger.warning("Playwright fallback is unavailable", exc_info=True)
            await self.close()
            self.enabled = False
        return self._browser is not None

    async def __aexit__(self, *_args) -> None:
        await self.close()

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._manager:
            await self._manager.stop()
            self._manager = None

    async def description(self, url: str) -> str | None:
        if not await self._ensure_browser():
            return None
        page = await self._browser.new_page(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        )
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25_000)
            selector = ".show-more-less-html__markup, .description__text"
            await page.locator(selector).first.wait_for(timeout=8_000)
            return clean_text(await page.locator(selector).first.inner_text())
        except Exception:
            logger.info("Playwright could not read LinkedIn job %s", url)
            return None
        finally:
            await page.close()
