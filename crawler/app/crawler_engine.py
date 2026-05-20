"""
app/crawler_engine.py
=====================
Async worker-pool crawler.
Manages URL queue, concurrency, and per-URL strategy execution.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional, Set
from urllib.parse import urlparse, urlunparse


def _normalize(url: str) -> str:
    """Normalize URL — remove trailing slash, fragment, default ports."""
    p = urlparse(url)
    # Remove fragment, normalize path trailing slash
    path = p.path.rstrip("/") or "/"
    return urlunparse((p.scheme, p.netloc.lower(), path, p.params, p.query, ""))

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from app.core.config import settings
from app.core.interfaces import ICrawlStrategy
from app.core.logger import get_logger
from app.services.browser_mgr import BrowserManager

log = get_logger("CrawlerEngine")


class CrawlerEngine:
    def __init__(
        self,
        start_url:       str,
        browser_mgr:     BrowserManager,
        strategy:        ICrawlStrategy,
        max_pages:       Optional[int] = None,
        max_concurrency: int = 5,
    ) -> None:
        self.start_url       = start_url
        self.browser_mgr     = browser_mgr
        self.strategy        = strategy
        self.max_pages       = max_pages or 0          # 0 = unlimited
        self.max_concurrency = max_concurrency

        parsed         = urlparse(start_url)
        self.base_url  = f"{parsed.scheme}://{parsed.netloc}"

        self.visited: Set[str]      = set()
        self.queue:   asyncio.Queue = asyncio.Queue()
        self.queue.put_nowait(_normalize(start_url))

    # ── internal ──────────────────────────────────────────────────────

    async def _process(self, context, url: str) -> None:
        url = _normalize(url)
        if url in self.visited:
            return
        self.visited.add(url)
        page = None
        try:
            page = await context.new_page()

            # Block media and fonts to speed things up
            await page.route(
                "**/*",
                lambda r: r.abort()
                if r.request.resource_type in ("media", "font")
                else r.continue_(),
            )

            log.info(f"▶  {url}")
            try:
                await page.goto(url, timeout=settings.TIMEOUT, wait_until="networkidle")
            except PlaywrightTimeoutError:
                log.warning(f"Timeout on {url} — proceeding with partial load.")

            new_links = await self.strategy.execute(page, url)

            # Queue valid same-domain links
            if self.max_pages == 0 or len(self.visited) < self.max_pages:
                for link in new_links:
                    clean = _normalize(link.split("#")[0])
                    if clean.startswith(self.base_url) and clean not in self.visited:
                        await self.queue.put(clean)

        except Exception as exc:
            log.error(f"Error on {url}: {exc}")
        finally:
            if page:
                try:
                    await page.close()
                except Exception:
                    pass

    # ── public ────────────────────────────────────────────────────────

    async def run(self) -> None:
        t0 = time.perf_counter()
        log.info(f"Job started: {self.start_url}  concurrency={self.max_concurrency}")

        context = await self.browser_mgr.get_context()
        workers: Set[asyncio.Task] = set()

        while (not self.queue.empty() or workers) and (
            self.max_pages == 0 or len(self.visited) < self.max_pages
        ):
            while len(workers) < self.max_concurrency and not self.queue.empty():
                url = await self.queue.get()
                if _normalize(url) not in self.visited:
                    task = asyncio.create_task(self._process(context, url))
                    workers.add(task)
                    task.add_done_callback(workers.discard)

            await asyncio.sleep(0.25)

        if workers:
            await asyncio.gather(*workers, return_exceptions=True)

        await context.close()
        elapsed = time.perf_counter() - t0
        log.info(
            f"Job finished: {len(self.visited)} pages in {elapsed:.1f}s"
        )
