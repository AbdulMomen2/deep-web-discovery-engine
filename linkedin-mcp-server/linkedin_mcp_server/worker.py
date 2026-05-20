"""A single scraping worker: one LinkedIn account, one browser, one mouse state.

Each worker is completely self-contained:
- Its own browser profile directory (derived from its account slot index).
- Its own ``BrowserManager`` instance — no shared singleton.
- Its own ``MouseState`` so concurrent workers never corrupt each other.
- Its own ``RateLimitBudget`` for proactive throttling.
- Its own ``TimingProfile`` controlling the speed/stealth tradeoff.
- Its own ``TabPool`` for intra-worker tab parallelism (up to N tabs per worker).

Workers are created by ``WorkerPool`` and should not be instantiated directly.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator

from patchright.async_api import Page

from linkedin_mcp_server.core.browser import BrowserManager
from linkedin_mcp_server.core.exceptions import AuthenticationError, RateLimitError
from linkedin_mcp_server.rate_budget import RateLimitBudget
from linkedin_mcp_server.scraping import LinkedInExtractor
from linkedin_mcp_server.timing import TimingProfile, resolve_profile

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Per-worker mouse state
# ---------------------------------------------------------------------------

@dataclass
class MouseState:
    """Tracks the last known cursor position for one browser worker.

    Stored entirely in Python — nothing is written to the browser DOM.
    """
    x: float = 640.0
    y: float = 360.0

    def update(self, x: float, y: float) -> None:
        self.x = x
        self.y = y

    def position(self) -> tuple[float, float]:
        return self.x, self.y


# ---------------------------------------------------------------------------
# Tab pool (intra-worker parallelism)
# ---------------------------------------------------------------------------

# Default number of extra tabs per worker.  The primary page is always tab-0;
# the pool manages tabs 1..N-1 for parallel section scraping.
# Override via LINKEDIN_TABS_PER_WORKER env var.
import os as _os
_DEFAULT_TABS_PER_WORKER: int = int(_os.environ.get("LINKEDIN_TABS_PER_WORKER", "3"))


class TabPool:
    """Manages a pool of browser tabs for one worker.

    LinkedIn supports multiple tabs per authenticated session.  Using 3–5 tabs
    per worker allows parallel section scraping (e.g. experience + education +
    skills simultaneously) without needing additional accounts.

    Usage::

        async with worker.tab_pool.acquire() as page:
            await page.goto("https://www.linkedin.com/in/someone/details/experience/")
            text = await page.evaluate("() => document.body.innerText")

    The pool is lazy: tabs are created on first use and reused across calls.
    Closed/crashed tabs are replaced transparently.
    """

    def __init__(self, browser: BrowserManager, max_tabs: int = _DEFAULT_TABS_PER_WORKER) -> None:
        self._browser = browser
        self._max_tabs = max(1, max_tabs)
        self._available: asyncio.Queue[Page] = asyncio.Queue()
        self._all_pages: list[Page] = []
        self._lock = asyncio.Lock()
        self._initialized = False

    async def _ensure_initialized(self) -> None:
        """Create the initial tab pool on first use."""
        async with self._lock:
            if self._initialized:
                return
            for _ in range(self._max_tabs):
                page = await self._browser.new_page()
                self._all_pages.append(page)
                await self._available.put(page)
            self._initialized = True

    @asynccontextmanager
    async def acquire(self, *, timeout: float = 30.0) -> AsyncIterator[Page]:
        """Acquire a free tab, yield it, then return it to the pool.

        If all tabs are busy the caller waits up to *timeout* seconds.
        Closed/crashed tabs are replaced with a fresh one automatically.

        Example::

            async with worker.tab_pool.acquire() as page:
                await page.goto("https://www.linkedin.com/in/someone/")
        """
        await self._ensure_initialized()
        try:
            page = await asyncio.wait_for(self._available.get(), timeout=timeout)
        except asyncio.TimeoutError:
            raise asyncio.TimeoutError(
                f"No free tab available within {timeout}s "
                f"(pool size: {self._max_tabs})"
            ) from None

        # Replace crashed/closed tabs transparently
        if page.is_closed():
            try:
                page = await self._browser.new_page()
            except Exception as exc:
                logger.warning("TabPool: could not open replacement tab: %s", exc)
                raise

        try:
            yield page
        finally:
            if not page.is_closed():
                await self._available.put(page)
            else:
                # Tab crashed — open a replacement so the pool stays full
                try:
                    replacement = await self._browser.new_page()
                    await self._available.put(replacement)
                except Exception as exc:
                    logger.warning("TabPool: could not replace crashed tab: %s", exc)

    async def close(self) -> None:
        """Close all tabs in the pool."""
        for page in self._all_pages:
            try:
                if not page.is_closed():
                    await page.close()
            except Exception as exc:
                logger.debug("TabPool: error closing tab: %s", exc)
        self._all_pages.clear()
        self._initialized = False


# ---------------------------------------------------------------------------
# Worker status
# ---------------------------------------------------------------------------

class WorkerStatus:
    IDLE = "idle"
    BUSY = "busy"
    COOLING = "cooling"   # in rate-limit cooldown, not accepting new work
    FAILED = "failed"
    CLOSED = "closed"


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

@dataclass
class Worker:
    """One scraping worker bound to a single LinkedIn account.

    Attributes:
        worker_id:      Unique integer index within the pool (0-based).
        profile_dir:    Browser profile directory for this worker's account.
        cookie_path:    Path to the portable cookies.json for this account.
        timing:         Speed/stealth profile for this worker.
        mouse:          Per-worker cursor position state.
        budget:         Proactive rate-limit budget.
        status:         Current lifecycle status string.
        last_used_at:   Monotonic timestamp of the last tool call completion.
        request_count:  Total tool calls handled by this worker.
        error_count:    Consecutive errors since last successful call.
        _browser:       The live BrowserManager (None until started).
    """

    worker_id: int
    profile_dir: Path
    cookie_path: Path
    timing: TimingProfile = field(default=TimingProfile.BALANCED)

    mouse: MouseState = field(default_factory=MouseState)
    status: str = field(default=WorkerStatus.IDLE)
    last_used_at: float = field(default_factory=time.monotonic)
    request_count: int = 0
    error_count: int = 0

    _browser: BrowserManager | None = field(default=None, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    _tab_pool: TabPool | None = field(default=None, repr=False)

    # budget is initialised in __post_init__ so it can read self.timing
    budget: RateLimitBudget = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.budget = RateLimitBudget(self.worker_id, self.timing)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(
        self,
        *,
        headless: bool = True,
        user_agent: str | None = None,
        viewport: dict[str, int] | None = None,
        slow_mo: int = 0,
        chrome_path: str | None = None,
        proxy: str | None = None,
    ) -> None:
        """Launch the browser and authenticate via stored cookies.

        Raises:
            AuthenticationError: If the cookie import or feed validation fails.
        """
        if self._browser is not None:
            return  # already running

        vp = viewport or {"width": 1280, "height": 720}
        launch_kwargs: dict = {}
        if chrome_path:
            launch_kwargs["executable_path"] = chrome_path

        browser = BrowserManager(
            user_data_dir=self.profile_dir,
            headless=headless,
            slow_mo=slow_mo,
            user_agent=user_agent,
            viewport=vp,
            proxy=proxy,
            **launch_kwargs,
        )
        await browser.start()

        # Import portable cookies so this worker is authenticated
        if not await browser.import_cookies(self.cookie_path):
            await browser.close()
            raise AuthenticationError(
                f"Worker {self.worker_id}: cookie import failed from {self.cookie_path}. "
                "Re-run --add-account for this account slot."
            )

        # Navigate to the feed and perform a full authentication check.
        # This is the critical gate: a worker must not be marked IDLE unless
        # LinkedIn actually accepted the session.  Checking only for
        # domcontentloaded is insufficient — stale/expired cookies load the
        # feed URL but redirect to the login page.
        try:
            await browser.page.goto(
                "https://www.linkedin.com/feed/",
                wait_until="domcontentloaded",
                timeout=30_000,
            )
        except Exception as exc:
            await browser.close()
            raise AuthenticationError(
                f"Worker {self.worker_id}: feed navigation failed — {exc}"
            ) from exc

        # Resolve the remember-me / saved-account chooser if it appears.
        # This is common on first startup with freshly imported cookies.
        from linkedin_mcp_server.core.auth import (
            detect_auth_barrier,
            is_logged_in,
            resolve_remember_me_prompt,
        )
        try:
            if await resolve_remember_me_prompt(browser.page):
                logger.info(
                    "Worker %d: resolved remember-me prompt, re-checking auth",
                    self.worker_id,
                )
        except Exception as exc:
            logger.debug("Worker %d: remember-me resolution error (ignored): %s", self.worker_id, exc)

        # Verify the session is actually authenticated — not just that the
        # page loaded.  detect_auth_barrier catches login redirects, account
        # pickers, and checkpoint pages.  is_logged_in checks nav elements.
        try:
            barrier = await detect_auth_barrier(browser.page)
            if barrier:
                await browser.close()
                raise AuthenticationError(
                    f"Worker {self.worker_id}: auth barrier detected after cookie import "
                    f"({barrier}). Cookies may be expired — re-run --add-account."
                )

            if not await is_logged_in(browser.page):
                await browser.close()
                raise AuthenticationError(
                    f"Worker {self.worker_id}: not logged in after cookie import. "
                    "Cookies may be expired — re-run --add-account."
                )
        except AuthenticationError:
            raise
        except Exception as exc:
            await browser.close()
            raise AuthenticationError(
                f"Worker {self.worker_id}: auth validation failed — {exc}"
            ) from exc

        browser.is_authenticated = True
        self._browser = browser
        self._tab_pool = TabPool(browser, max_tabs=_DEFAULT_TABS_PER_WORKER)
        self.status = WorkerStatus.IDLE
        logger.info(
            "Worker %d started and authenticated (profile=%s, timing=%s, tabs=%d)",
            self.worker_id, self.profile_dir, self.timing.value, _DEFAULT_TABS_PER_WORKER,
        )

    async def close(self) -> None:
        """Gracefully close the browser for this worker."""
        self.status = WorkerStatus.CLOSED
        if self._tab_pool is not None:
            try:
                await self._tab_pool.close()
            except Exception as exc:
                logger.warning("Worker %d tab pool close error: %s", self.worker_id, exc)
            finally:
                self._tab_pool = None
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception as exc:
                logger.warning("Worker %d close error: %s", self.worker_id, exc)
            finally:
                self._browser = None

    # ------------------------------------------------------------------
    # Page / extractor access
    # ------------------------------------------------------------------

    @property
    def page(self) -> Page:
        if self._browser is None:
            raise RuntimeError(f"Worker {self.worker_id} browser is not running")
        return self._browser.page

    @property
    def tab_pool(self) -> TabPool:
        """Return the tab pool for this worker.

        Use this to acquire extra tabs for parallel section scraping::

            async with worker.tab_pool.acquire() as page:
                extractor = LinkedInExtractor(page)
                result = await extractor.scrape_person(username, sections)

        Raises RuntimeError if the worker has not been started yet.
        """
        if self._tab_pool is None:
            raise RuntimeError(
                f"Worker {self.worker_id} tab pool is not available — "
                "call worker.start() first."
            )
        return self._tab_pool

    def make_extractor(self) -> LinkedInExtractor:
        """Return a ``LinkedInExtractor`` bound to this worker's page."""
        return LinkedInExtractor(self.page)

    # ------------------------------------------------------------------
    # Rate-limit integration
    # ------------------------------------------------------------------

    async def wait_for_budget(self) -> None:
        """Block until the rate budget allows the next request.

        Called by the pool before yielding the worker to a tool call.
        Transitions the worker to COOLING status while waiting so the pool
        knows not to count it as available for other callers.
        """
        if self.budget.in_cooldown:
            self.status = WorkerStatus.COOLING
        await self.budget.wait_if_needed()
        if self.status == WorkerStatus.COOLING:
            self.status = WorkerStatus.IDLE

    def handle_rate_limit_error(self, error: RateLimitError) -> None:
        """Record a detected rate limit and enter cooldown."""
        self.budget.record_rate_limit(error.suggested_wait_time)
        self.status = WorkerStatus.COOLING

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    @property
    def is_available(self) -> bool:
        """True when the worker can accept a new tool call."""
        return (
            self.status == WorkerStatus.IDLE
            and self._browser is not None
            and self._browser.is_authenticated
            and not self.budget.in_cooldown
        )

    def acquire(self) -> None:
        """Mark this worker as busy. Call before dispatching a tool call."""
        self.status = WorkerStatus.BUSY

    def release(self, *, success: bool, rate_limited: bool = False) -> None:
        """Return the worker to idle after a tool call completes.

        Args:
            success:      True if the tool call completed without error.
            rate_limited: True if a RateLimitError was caught during the call.
        """
        if self.status == WorkerStatus.CLOSED:
            return

        self.last_used_at = time.monotonic()
        self.request_count += 1

        if rate_limited:
            # budget.record_rate_limit was already called; stay in COOLING
            # so the pool doesn't immediately re-dispatch to this worker
            self.status = WorkerStatus.COOLING
            return

        if success:
            self.error_count = 0
            self.budget.record_success()
            self.budget.record_request()
            self.status = WorkerStatus.IDLE
        else:
            self.error_count += 1
            self.budget.record_request()
            self.status = (
                WorkerStatus.FAILED if self.error_count >= 3 else WorkerStatus.IDLE
            )

    # ------------------------------------------------------------------
    # Timing helpers (used by human_input and utils)
    # ------------------------------------------------------------------

    def set_timing(self, profile: TimingProfile | str) -> None:
        """Change the timing profile at runtime and update the budget."""
        self.timing = resolve_profile(profile)
        self.budget.update_profile(self.timing)
        logger.debug("Worker %d timing set to %s", self.worker_id, self.timing.value)
