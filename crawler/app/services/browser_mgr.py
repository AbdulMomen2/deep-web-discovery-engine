"""
services/browser_mgr.py
=======================
Playwright browser lifecycle manager.
"""
from __future__ import annotations

from playwright.async_api import async_playwright, Browser, BrowserContext, Playwright

from app.core.config import settings
from app.core.logger import get_logger

log = get_logger("BrowserManager")


class BrowserManager:
    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=settings.HEADLESS,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        log.info("Browser started.")

    async def stop(self) -> None:
        if self._browser:   await self._browser.close()
        if self._playwright: await self._playwright.stop()
        log.info("Browser stopped.")

    async def get_context(self) -> BrowserContext:
        if not self._browser:
            raise RuntimeError("Call BrowserManager.start() first.")
        return await self._browser.new_context(
            user_agent=settings.USER_AGENT,
            viewport={"width": 1920, "height": 1080},
        )
