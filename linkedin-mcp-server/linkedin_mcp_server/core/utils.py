"""Utility functions for scraping operations."""

import asyncio
import logging
import random

from patchright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from .exceptions import RateLimitError

logger = logging.getLogger(__name__)


def _human_delay(min_s: float, max_s: float) -> float:
    """Return a randomized delay sampled from a Gaussian distribution.

    The mean is the midpoint of [min_s, max_s] and the standard deviation is
    one quarter of the range, so ~95 % of samples fall within the bounds.
    The result is clamped to [min_s, max_s] to avoid extreme outliers.
    """
    mean = (min_s + max_s) / 2.0
    std = (max_s - min_s) / 4.0
    return max(min_s, min(max_s, random.gauss(mean, std)))


async def detect_rate_limit(page: Page) -> None:
    """Detect if LinkedIn has rate-limited or security-challenged the session.

    Checks in order:
    1. URL contains /checkpoint or /authwall (hard security challenge)
    2. URL contains /login or /authwall variants (auth redirect = session dead)
    3. Body text contains rate-limit phrases on error-shaped pages (hard throttle)
    4. Soft throttle: <main> is present but contains only noise/empty content
       AND the page title signals an error or the URL is a known error pattern.

    The body-text heuristic (3) only runs on pages without a ``<main>`` element
    and with short body text (<2000 chars), since real rate-limit pages are
    minimal error pages.  This avoids false positives from profile content
    that happens to contain phrases like "slow down" or "try again later".

    Raises:
        RateLimitError: If any rate-limiting or security challenge is detected.
    """
    current_url = page.url

    # 1. Hard security challenge URLs
    if "linkedin.com/checkpoint" in current_url or "authwall" in current_url:
        raise RateLimitError(
            "LinkedIn security checkpoint detected. "
            "You may need to verify your identity or wait before continuing.",
            suggested_wait_time=30,
        )

    # 2. Soft throttle: LinkedIn sometimes redirects to a "429-like" page
    #    that has a <main> but with a very short, error-shaped body.
    #    Detect by checking the page title for known error signals.
    try:
        title = (await page.title()).strip().lower()
        _THROTTLE_TITLE_MARKERS = (
            "too many requests",
            "rate limit",
            "access denied",
            "blocked",
            "error | linkedin",
            "page not found",  # sometimes shown on rate-limited profile pages
        )
        if any(marker in title for marker in _THROTTLE_TITLE_MARKERS):
            raise RateLimitError(
                f"LinkedIn rate limit or access error detected (page title: {title!r}). "
                "Wait before retrying.",
                suggested_wait_time=60,
            )
    except RateLimitError:
        raise
    except Exception:
        pass  # title check is best-effort

    # 3. Hard throttle: error-shaped pages (no <main>, short body text)
    try:
        has_main = await page.locator("main").count() > 0
        if has_main:
            # 4. Soft throttle on pages that have <main> but it's suspiciously
            #    short — LinkedIn sometimes serves a near-empty <main> when
            #    throttling a specific resource (e.g. a profile that's been
            #    viewed too many times).  Only flag this if the URL looks like
            #    a content page (not a search or feed page which can legitimately
            #    be short on first load).
            _CONTENT_URL_PATTERNS = ("/in/", "/company/", "/jobs/view/")
            is_content_page = any(p in current_url for p in _CONTENT_URL_PATTERNS)
            if is_content_page:
                try:
                    main_text = await page.locator("main").inner_text(timeout=1500)
                    if main_text and len(main_text.strip()) < 80:
                        # <main> exists but has almost no content — likely throttled
                        raise RateLimitError(
                            "LinkedIn returned near-empty content page — "
                            "possible soft rate limit. Wait before retrying.",
                            suggested_wait_time=45,
                        )
                except RateLimitError:
                    raise
                except Exception:
                    pass
            return  # Normal page with content, skip body text heuristic

        body_text = await page.locator("body").inner_text(timeout=1000)
        if body_text and len(body_text) < 2000:
            body_lower = body_text.lower()
            _RATE_LIMIT_PHRASES = (
                "too many requests",
                "rate limit",
                "slow down",
                "try again later",
                "unusual activity",
                "suspicious activity",
                "verify your identity",
                "security check",
            )
            if any(phrase in body_lower for phrase in _RATE_LIMIT_PHRASES):
                raise RateLimitError(
                    "Rate limit message detected on page.",
                    suggested_wait_time=30,
                )
    except RateLimitError:
        raise
    except PlaywrightTimeoutError:
        pass


async def scroll_to_bottom(
    page: Page, pause_time: float = 1.0, max_scrolls: int = 10
) -> None:
    """Scroll toward the bottom of the page to trigger lazy loading.

    Mimics human scroll behaviour:
    - Variable scroll distance per step (200–700 px).
    - Randomized pause between steps drawn from a Gaussian around *pause_time*.
    - Occasional short back-scroll (humans rarely scroll in a perfect straight
      line downward).
    - Stops early when the page height stops growing (content fully loaded).

    Args:
        page: Patchright page object
        pause_time: Approximate time to pause between scrolls (seconds).
                    Each actual pause is randomized around this value.
        max_scrolls: Maximum number of scroll steps.
    """
    current_y = 0

    for i in range(max_scrolls):
        previous_height = await page.evaluate("document.body.scrollHeight")

        # Randomize scroll distance: 200–700 px per step
        step = random.randint(200, 700)

        # Occasionally scroll back a little (10 % chance) to mimic re-reading
        if i > 0 and random.random() < 0.10:
            back_step = random.randint(50, 200)
            current_y = max(0, current_y - back_step)
            await page.evaluate(f"window.scrollTo(0, {current_y})")
            await asyncio.sleep(_human_delay(0.2, 0.6))

        current_y += step
        await page.evaluate(f"window.scrollTo(0, {current_y})")

        # Randomized pause: Gaussian around pause_time, ±50 %
        actual_pause = _human_delay(pause_time * 0.5, pause_time * 1.5)
        await asyncio.sleep(actual_pause)

        new_height = await page.evaluate("document.body.scrollHeight")
        if new_height == previous_height and current_y >= new_height:
            logger.debug("Reached bottom after %d scroll steps", i + 1)
            break


async def scroll_job_sidebar(
    page: Page, pause_time: float = 1.0, max_scrolls: int = 10
) -> None:
    """Scroll the job search sidebar to load all job cards.

    LinkedIn renders job search results in a scrollable sidebar container,
    not the main page body. This function finds that container by locating
    a job card link and walking up to its scrollable ancestor, then scrolls
    it iteratively until no new content loads.

    Scroll behaviour is randomized to mimic human interaction:
    - Variable scroll distance per step (150–500 px).
    - Randomized pause between steps drawn from a Gaussian around *pause_time*.
    - Occasional back-scroll (10 % chance) to simulate re-reading.

    Args:
        page: Patchright page object
        pause_time: Approximate time to pause between scrolls (seconds).
        max_scrolls: Maximum number of scroll attempts
    """
    # Wait for at least one job card link to render before scrolling
    try:
        await page.wait_for_selector('a[href*="/jobs/view/"]', timeout=5000)
    except PlaywrightTimeoutError:
        logger.debug("No job card links found, skipping sidebar scroll")
        return

    # Build per-step timing params to pass into the browser context
    step_delays: list[float] = []
    step_distances: list[int] = []
    back_scroll_flags: list[bool] = []
    for i in range(max_scrolls):
        step_delays.append(_human_delay(pause_time * 0.5, pause_time * 1.5))
        step_distances.append(random.randint(150, 500))
        back_scroll_flags.append(i > 0 and random.random() < 0.10)

    scrolled = await page.evaluate(
        """async ({stepDelays, stepDistances, backScrollFlags, maxScrolls}) => {
            const link = document.querySelector('a[href*="/jobs/view/"]');
            if (!link) return -2;

            let container = link.parentElement;
            while (container && container !== document.body) {
                const style = window.getComputedStyle(container);
                const overflowY = style.overflowY;
                if ((overflowY === 'auto' || overflowY === 'scroll')
                    && container.scrollHeight > container.clientHeight) {
                    break;
                }
                container = container.parentElement;
            }

            if (!container || container === document.body) {
                return -1;
            }

            let scrollCount = 0;
            let currentTop = 0;
            for (let i = 0; i < maxScrolls; i++) {
                const prevHeight = container.scrollHeight;

                // Occasional back-scroll
                if (backScrollFlags[i]) {
                    const backStep = Math.floor(Math.random() * 150) + 50;
                    currentTop = Math.max(0, currentTop - backStep);
                    container.scrollTop = currentTop;
                    await new Promise(r => setTimeout(r, stepDelays[i] * 400));
                }

                currentTop += stepDistances[i];
                container.scrollTop = currentTop;
                await new Promise(r => setTimeout(r, stepDelays[i] * 1000));

                if (container.scrollHeight === prevHeight && currentTop >= container.scrollHeight) break;
                scrollCount++;
            }
            return scrollCount;
        }""",
        {
            "stepDelays": step_delays,
            "stepDistances": step_distances,
            "backScrollFlags": back_scroll_flags,
            "maxScrolls": max_scrolls,
        },
    )
    if scrolled == -2:
        logger.debug("Job card link disappeared before evaluate, skipping scroll")
    elif scrolled == -1:
        logger.debug("No scrollable container found for job sidebar")
    elif scrolled:
        logger.debug("Scrolled job sidebar %d times", scrolled)
    else:
        logger.debug("Job sidebar container found but no new content loaded")


async def _scroll_activity_feed(
    page: Page, pause_time: float = 1.2, max_scrolls: int = 10
) -> None:
    """Scroll the LinkedIn activity feed container to load posts.

    The activity feed (``/recent-activity/all/``) renders posts inside a
    virtualized scroll container — **not** the document body.  Calling
    ``window.scrollTo()`` has no effect on post loading.  This function
    locates the correct scrollable ancestor of the first post element and
    scrolls it, falling back to ``window`` if no container is found.

    Args:
        page:        Patchright page object.
        pause_time:  Approximate pause between scroll steps (seconds).
        max_scrolls: Maximum number of scroll steps.
    """
    step_delays: list[float] = []
    step_distances: list[int] = []
    back_scroll_flags: list[bool] = []
    for i in range(max_scrolls):
        step_delays.append(_human_delay(pause_time * 0.6, pause_time * 1.4))
        step_distances.append(random.randint(400, 900))
        back_scroll_flags.append(i > 0 and random.random() < 0.08)

    scrolled = await page.evaluate(
        """async ({ stepDelays, stepDistances, backScrollFlags, maxScrolls }) => {
            // Candidate selectors for the feed scroll container, most-specific first
            const FEED_SELECTORS = [
                '.scaffold-finite-scroll__content',
                '[data-finite-scroll-hotkey-context]',
                '.profile-creator-shared-feed-update__container',
            ];

            // Try to find the feed container directly
            let container = null;
            for (const sel of FEED_SELECTORS) {
                const el = document.querySelector(sel);
                if (el) { container = el; break; }
            }

            // If no named container, walk up from the first post element
            if (!container) {
                const firstPost = document.querySelector(
                    'main article, main [data-urn], main .feed-shared-update-v2, main .occludable-update'
                );
                if (firstPost) {
                    let el = firstPost.parentElement;
                    while (el && el !== document.body) {
                        const style = window.getComputedStyle(el);
                        if (
                            (style.overflowY === 'auto' || style.overflowY === 'scroll') &&
                            el.scrollHeight > el.clientHeight + 20
                        ) {
                            container = el;
                            break;
                        }
                        el = el.parentElement;
                    }
                }
            }

            // Final fallback: scroll window
            const useWindow = !container;
            let currentTop = container ? container.scrollTop : window.scrollY;
            let scrollCount = 0;

            for (let i = 0; i < maxScrolls; i++) {
                const prevHeight = container
                    ? container.scrollHeight
                    : document.body.scrollHeight;

                // Occasional back-scroll
                if (backScrollFlags[i]) {
                    const back = Math.floor(Math.random() * 200) + 80;
                    currentTop = Math.max(0, currentTop - back);
                    if (useWindow) window.scrollTo(0, currentTop);
                    else container.scrollTop = currentTop;
                    await new Promise(r => setTimeout(r, stepDelays[i] * 300));
                }

                currentTop += stepDistances[i];
                if (useWindow) window.scrollTo(0, currentTop);
                else container.scrollTop = currentTop;

                await new Promise(r => setTimeout(r, stepDelays[i] * 1000));

                const newHeight = container
                    ? container.scrollHeight
                    : document.body.scrollHeight;

                if (newHeight === prevHeight) {
                    const atBottom = useWindow
                        ? (window.scrollY + window.innerHeight >= document.body.scrollHeight - 50)
                        : (container.scrollTop + container.clientHeight >= container.scrollHeight - 50);
                    if (atBottom) break;
                }
                scrollCount++;
            }
            return scrollCount;
        }""",
        {
            "stepDelays": step_delays,
            "stepDistances": step_distances,
            "backScrollFlags": back_scroll_flags,
            "maxScrolls": max_scrolls,
        },
    )
    logger.debug("Activity feed scrolled %s steps", scrolled)


async def handle_modal_close(page: Page) -> bool:
    """Close any popup modals that might be blocking content.

    Returns:
        True if a modal was closed, False otherwise
    """
    from linkedin_mcp_server.core.human_input import human_move_and_click, _idle_micro_drift

    try:
        close_button = page.locator(
            'button[aria-label="Dismiss"], '
            'button[aria-label="Close"], '
            "button.artdeco-modal__dismiss"
        ).first

        if await close_button.is_visible(timeout=1000):
            await human_move_and_click(page, close_button)
            pause = _human_delay(0.3, 0.7)
            # Fill the post-click pause with idle drift instead of dead silence
            await _idle_micro_drift(page, pause)
            logger.debug("Closed modal")
            return True
    except PlaywrightTimeoutError:
        pass
    except Exception as e:
        logger.debug("Error closing modal: %s", e)

    return False
