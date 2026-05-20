"""
Google Maps Business Scraper — v7
==================================

v7 FIXES:
  - Headless-compatible scrolling: uses keyboard (End key + ArrowDown),
    mouse wheel on the feed element, AND scrollTo — all three in combination.
  - Viewport set to 1920x1080 so the feed renders fully in headless mode.
  - User-agent spoofing to avoid headless detection.
  - Extra wait after each scroll to let lazy-loaded content attach.

INPUT FORMAT (input.txt) — one search per line:
    restaurants in Mirpur, Dhaka
    Grameenphone
    # lines starting with # are ignored

USAGE:
    python gmaps_scraper.py                    # reads input.txt
    python gmaps_scraper.py -s "restaurants in Mirpur, Dhaka"
    python gmaps_scraper.py -t 20              # limit results per search
    python gmaps_scraper.py --headless         # run in headless mode
"""

import datetime
import logging
import os
import re
import sys
import time
import argparse
from dataclasses import dataclass, asdict, field
from typing import Optional

import pandas as pd
from playwright.sync_api import sync_playwright, Page, TimeoutError as PlaywrightTimeoutError

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Business:
    name:            Optional[str]   = None
    business_type:   Optional[str]   = None
    address:         Optional[str]   = None
    phone_number:    Optional[str]   = None
    domain:          Optional[str]   = None
    website:         Optional[str]   = None
    hours:           Optional[str]   = None
    plus_code:       Optional[str]   = None
    latitude:        Optional[float] = None
    longitude:       Optional[float] = None
    reviews_count:   Optional[int]   = None
    reviews_average: Optional[float] = None
    search_query:    Optional[str]   = None
    category:        Optional[str]   = None
    location:        Optional[str]   = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Business):
            return NotImplemented
        return self._dedup_key() == other._dedup_key()

    def __hash__(self) -> int:
        return hash(self._dedup_key())

    def _dedup_key(self) -> tuple:
        parts = [self.name]
        if self.domain:
            parts.append(f"domain:{self.domain}")
        if self.phone_number:
            parts.append(f"phone:{self.phone_number}")
        return tuple(parts)


@dataclass
class BusinessList:
    business_list: list = field(default_factory=list)
    _seen:         set  = field(default_factory=set, repr=False)

    @staticmethod
    def _output_dir() -> str:
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        path = os.path.join("GMaps Data", today)
        os.makedirs(path, exist_ok=True)
        return path

    def add(self, business: Business) -> bool:
        if business in self._seen:
            return False
        self._seen.add(business)
        self.business_list.append(business)
        return True

    def __len__(self) -> int:
        return len(self.business_list)

    def dataframe(self) -> pd.DataFrame:
        return pd.json_normalize((asdict(b) for b in self.business_list), sep="_")

    @staticmethod
    def _safe_filename(raw: str) -> str:
        return re.sub(r'[\\/*?:"<>|]', "_", raw).replace(" ", "_")[:100]

    def save_to_excel(self, label: str) -> str:
        path = os.path.join(self._output_dir(), self._safe_filename(label) + ".xlsx")
        self.dataframe().to_excel(path, index=False)
        log.info("Saved Excel -> %s", path)
        return path

    def save_to_csv(self, label: str) -> str:
        path = os.path.join(self._output_dir(), self._safe_filename(label) + ".csv")
        self.dataframe().to_csv(path, index=False)
        log.info("Saved CSV  -> %s", path)
        return path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def extract_coordinates(url: str) -> tuple[Optional[float], Optional[float]]:
    try:
        match = re.search(r'/@(-?\d+\.\d+),(-?\d+\.\d+)', url)
        if match:
            return float(match.group(1)), float(match.group(2))
    except Exception:
        pass
    return None, None


def parse_category_location(search_for: str) -> tuple[str, str]:
    parts = search_for.strip().split(" in ", maxsplit=1)
    category = parts[0].strip()
    location = parts[1].strip() if len(parts) > 1 else ""
    return category, location


def build_website_url(domain: str) -> str:
    domain = domain.strip()
    if domain.startswith("http://") or domain.startswith("https://"):
        return domain
    if domain.startswith("www."):
        return f"https://{domain}"
    return f"https://www.{domain}"


def get_text(page: Page, selector: str) -> Optional[str]:
    try:
        el = page.locator(selector)
        if el.count() > 0:
            return el.first.inner_text().strip() or None
    except Exception:
        pass
    return None


def get_attr(page: Page, selector: str, attr: str) -> Optional[str]:
    try:
        el = page.locator(selector)
        if el.count() > 0:
            return el.first.get_attribute(attr)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------

SEL = {
    "listing_links": 'a[href*="https://www.google.com/maps/place"]',
    "result_feed":   'div[role="feed"]',
    "name":          "h1.DUwDvf",
    "business_type": "button.DkEaL",
    "address":  'button[data-item-id="address"] .fontBodyMedium',
    "phone":    'button[data-item-id^="phone:tel:"] .fontBodyMedium',
    "website":  'a[data-item-id="authority"] .fontBodyMedium',
    "hours_btn":  'button[data-item-id="oh"] .fontBodyMedium',
    "hours_aria": 'button[data-item-id="oh"]',
    "plus_code": 'button[data-item-id="oloc"] .fontBodyMedium',
    "review_count": 'div[jsaction="pane.reviewChart.moreReviews"] span',
    "review_avg":   'div[jsaction="pane.reviewChart.moreReviews"] div[role="img"]',
}

CONSENT_SELECTORS = [
    'button[aria-label="Accept all"]',
    'button[aria-label="Reject all"]',
    'form[action*="consent"] button',
    'button:has-text("Accept all")',
    'button:has-text("Agree")',
    'button:has-text("I agree")',
    'button:has-text("Accept")',
]

MAX_RETRIES   = 3
SCROLL_PAUSE  = 3000   # ms — slightly longer for headless
CLICK_TIMEOUT = 10_000
PAGE_TIMEOUT  = 30_000

END_OF_LIST_TEXTS = [
    "You've reached the end of the list",
    "You've reached the end",
    "end of list",
]
END_OF_LIST_CSS = '[class*="HlvSq"]'

# Real Chrome UA — avoids headless detection
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# Consent dialog
# ---------------------------------------------------------------------------

def dismiss_consent_dialog(page: Page) -> None:
    log.info("Checking for consent / cookie dialog...")
    for sel in CONSENT_SELECTORS:
        try:
            btn = page.locator(sel).first
            btn.wait_for(state="visible", timeout=2000)
            btn.click()
            log.info("Dismissed consent dialog via: %s", sel)
            page.wait_for_timeout(1500)
            return
        except Exception:
            continue
    log.info("No consent dialog found.")


# ---------------------------------------------------------------------------
# Headless-compatible feed scroll
# ---------------------------------------------------------------------------

def _scroll_feed_once(page: Page) -> None:
    """
    Triple-method scroll — works in both headed and headless mode.

    1. JavaScript scrollTo(scrollHeight) on the feed element.
    2. Mouse wheel delta over the feed's bounding box centre.
    3. Focus the last visible card and press End / ArrowDown to force
       keyboard-driven scroll (most reliable in headless).
    """
    feed = page.locator(SEL["result_feed"])

    if feed.count() == 0:
        # No feed wrapper — fall back to full-page wheel
        page.mouse.wheel(0, 15000)
        return

    el = feed.first

    # Method 1 — JS scroll to bottom
    try:
        el.evaluate(
            "node => node.scrollTo({ top: node.scrollHeight, behavior: 'instant' })"
        )
    except Exception:
        pass

    page.wait_for_timeout(400)

    # Method 2 — Mouse wheel centred on the feed element
    try:
        box = el.bounding_box()
        if box:
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            page.mouse.move(cx, cy)
            page.mouse.wheel(0, 10000)
    except Exception:
        pass

    page.wait_for_timeout(300)

    # Method 3 — Focus last listing link and press End key
    try:
        links = page.locator(SEL["listing_links"]).all()
        if links:
            last = links[-1]
            last.scroll_into_view_if_needed(timeout=2000)
            last.focus(timeout=2000)
            page.keyboard.press("End")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Step 1: Collect all place URLs from the feed (no clicking)
# ---------------------------------------------------------------------------

def collect_place_urls(page: Page, total: Optional[int]) -> list[str]:
    """
    Scroll the results feed to the end and harvest every unique place URL.
    Returns a deduplicated list of Google Maps place URLs.
    """
    sel = SEL["listing_links"]

    try:
        page.wait_for_selector(sel, state="visible", timeout=15_000)
    except PlaywrightTimeoutError:
        log.warning("No listing links appeared — 0 results for this search.")
        return []

    previously_counted = 0
    no_change_streak   = 0
    MAX_NO_CHANGE      = 5

    while True:
        # ── End-of-list sentinel ────────────────────────────────────────────
        reached_end = False
        for phrase in END_OF_LIST_TEXTS:
            try:
                if page.locator(f"text={phrase}").count() > 0:
                    reached_end = True
                    log.info("End-of-list sentinel: '%s'", phrase)
                    break
            except Exception:
                pass
        if not reached_end:
            try:
                if page.locator(END_OF_LIST_CSS).count() > 0:
                    reached_end = True
                    log.info("End-of-list CSS sentinel detected.")
            except Exception:
                pass
        if reached_end:
            break

        # ── Scroll ──────────────────────────────────────────────────────────
        _scroll_feed_once(page)
        page.wait_for_timeout(SCROLL_PAUSE)

        current_count = page.locator(sel).count()
        log.info("Cards in feed: %d", current_count)

        if total is not None and current_count >= total:
            log.info("Reached requested total (%d).", total)
            break

        if current_count == previously_counted:
            no_change_streak += 1
            log.debug("No change streak: %d/%d", no_change_streak, MAX_NO_CHANGE)
            if no_change_streak >= MAX_NO_CHANGE:
                log.info(
                    "No new cards after %d scrolls — done (%d total).",
                    MAX_NO_CHANGE, current_count,
                )
                break
            page.wait_for_timeout(2000)  # extra wait before retry
        else:
            no_change_streak   = 0
            previously_counted = current_count

    # ── Extract unique URLs ─────────────────────────────────────────────────
    all_anchors = page.locator(sel).all()
    if total is not None:
        all_anchors = all_anchors[:total]

    seen_urls: set[str] = set()
    urls: list[str] = []
    for anchor in all_anchors:
        try:
            href = anchor.get_attribute("href")
            if href and href not in seen_urls:
                seen_urls.add(href)
                urls.append(href)
        except Exception:
            pass

    log.info("Unique place URLs collected: %d", len(urls))
    return urls


# ---------------------------------------------------------------------------
# Step 2: Scrape each place URL directly
# ---------------------------------------------------------------------------

def scrape_place_url(page: Page, url: str, search_for: str) -> Optional[Business]:
    category, location = parse_category_location(search_for)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
            page.wait_for_selector(SEL["name"], state="visible", timeout=CLICK_TIMEOUT)

            b = Business(
                search_query=search_for,
                category=category,
                location=location,
            )

            b.name          = get_text(page, SEL["name"])
            b.business_type = get_text(page, SEL["business_type"])
            b.address       = get_text(page, SEL["address"])
            b.phone_number  = get_text(page, SEL["phone"])

            raw_domain = get_text(page, SEL["website"])
            if raw_domain:
                b.domain  = raw_domain
                b.website = build_website_url(raw_domain)

            hours_text = get_text(page, SEL["hours_btn"])
            if hours_text:
                b.hours = hours_text
            else:
                aria = get_attr(page, SEL["hours_aria"], "aria-label")
                if aria:
                    b.hours = aria.strip()

            b.plus_code = get_text(page, SEL["plus_code"])

            rc_text = get_text(page, SEL["review_count"])
            if rc_text:
                try:
                    b.reviews_count = int(rc_text.split()[0].replace(",", "").strip())
                except (ValueError, IndexError):
                    pass

            ra_aria = get_attr(page, SEL["review_avg"], "aria-label")
            if ra_aria:
                try:
                    b.reviews_average = float(
                        ra_aria.split()[0].replace(",", ".").strip()
                    )
                except (ValueError, IndexError):
                    pass

            b.latitude, b.longitude = extract_coordinates(page.url)
            return b

        except PlaywrightTimeoutError:
            log.warning("Timeout attempt %d/%d: %s", attempt, MAX_RETRIES, url)
            time.sleep(2)
        except Exception as exc:
            log.warning("Error attempt %d/%d: %s", attempt, MAX_RETRIES, exc)
            time.sleep(2)

    log.error("Gave up: %s", url)
    return None


# ---------------------------------------------------------------------------
# Direct-place scraper (single result, no feed)
# ---------------------------------------------------------------------------

def scrape_direct_place(page: Page, search_for: str) -> Optional[Business]:
    category, location = parse_category_location(search_for)
    b = Business(search_query=search_for, category=category, location=location)

    b.name          = get_text(page, SEL["name"])
    b.business_type = get_text(page, SEL["business_type"])
    b.address       = get_text(page, SEL["address"])
    b.phone_number  = get_text(page, SEL["phone"])
    b.plus_code     = get_text(page, SEL["plus_code"])

    raw_domain = get_text(page, SEL["website"])
    if raw_domain:
        b.domain  = raw_domain
        b.website = build_website_url(raw_domain)

    hours_text = get_text(page, SEL["hours_btn"])
    if hours_text:
        b.hours = hours_text
    else:
        aria = get_attr(page, SEL["hours_aria"], "aria-label")
        if aria:
            b.hours = aria.strip()

    rc_text = get_text(page, SEL["review_count"])
    if rc_text:
        try:
            b.reviews_count = int(rc_text.split()[0].replace(",", "").strip())
        except (ValueError, IndexError):
            pass

    ra_aria = get_attr(page, SEL["review_avg"], "aria-label")
    if ra_aria:
        try:
            b.reviews_average = float(ra_aria.split()[0].replace(",", ".").strip())
        except (ValueError, IndexError):
            pass

    b.latitude, b.longitude = extract_coordinates(page.url)
    return b


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------

def load_searches_from_file(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as fh:
        return [
            ln.strip()
            for ln in fh
            if ln.strip() and not ln.strip().startswith("#")
        ]


def build_search_list(args) -> list[str]:
    if args.search:
        return [args.search.strip()]

    input_path = os.path.join(os.getcwd(), "input.txt")
    if not os.path.exists(input_path):
        log.error(
            "No -s argument and no input.txt found at %s\n\n"
            "Create input.txt — one search per line, e.g.:\n"
            "  restaurants in Mirpur, Dhaka\n"
            "  Grameenphone\n",
            input_path,
        )
        sys.exit(1)

    searches = load_searches_from_file(input_path)
    if not searches:
        log.error("input.txt has no valid lines (all blank or #-comments).")
        sys.exit(1)

    log.info("Loaded %d search(es) from %s:", len(searches), input_path)
    for i, s in enumerate(searches, 1):
        log.info("  %d. %s", i, s)
    return searches


# ---------------------------------------------------------------------------
# Search interaction
# ---------------------------------------------------------------------------

def search_on_maps(page: Page, query: str) -> None:
    log.info("Locating search box...")
    search_box = page.get_by_role("combobox")
    search_box.wait_for(state="visible", timeout=15_000)
    search_box.click()
    time.sleep(0.5)
    search_box.clear()
    search_box.type(query, delay=80)
    time.sleep(0.5)
    typed = search_box.input_value()
    log.info("Confirmed in search box: '%s'", typed)
    search_box.press("Enter")
    log.info("Enter pressed — waiting for results...")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(description="Google Maps Scraper v7")
    parser.add_argument("-s", "--search", type=str,
                        help="Single search term (overrides input.txt)")
    parser.add_argument("-t", "--total", type=int, default=None,
                        help="Max listings per search (default: all)")
    parser.add_argument("--headless", action="store_true",
                        help="Run browser in headless mode")
    return parser.parse_args()


def main():
    args        = parse_args()
    search_list = build_search_list(args)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=args.headless,
            slow_mo=50,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        try:
            ctx = browser.new_context(
                locale="en-GB",
                viewport={"width": 1920, "height": 1080},
                user_agent=USER_AGENT,
                # Tell the page JS that it is NOT headless
                java_script_enabled=True,
            )
            # Mask navigator.webdriver flag
            ctx.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page = ctx.new_page()
            page.set_default_timeout(PAGE_TIMEOUT)

            log.info("Opening Google Maps (headless=%s)...", args.headless)
            page.goto("https://www.google.com/maps", wait_until="domcontentloaded")
            time.sleep(3)
            dismiss_consent_dialog(page)

            for idx, search_for in enumerate(search_list):
                log.info("=== Search %d/%d: '%s'", idx + 1, len(search_list), search_for)

                if idx > 0:
                    page.goto("https://www.google.com/maps", wait_until="domcontentloaded")
                    time.sleep(2)
                    dismiss_consent_dialog(page)

                search_on_maps(page, search_for)

                try:
                    page.wait_for_selector(
                        SEL["listing_links"], state="visible", timeout=15_000
                    )
                except PlaywrightTimeoutError:
                    if page.locator(SEL["name"]).count() > 0:
                        log.info("Direct place result — scraping single entry.")
                        b = scrape_direct_place(page, search_for)
                        if b:
                            bl = BusinessList()
                            bl.add(b)
                            bl.save_to_excel(search_for)
                            bl.save_to_csv(search_for)
                            log.info("Saved: %s", b.name)
                    else:
                        log.warning("No results for '%s' — skipping.", search_for)
                    continue

                # ── Phase 1: collect all URLs ───────────────────────────────
                log.info("Phase 1: scrolling feed to collect all place URLs...")
                place_urls = collect_place_urls(page, args.total)

                if not place_urls:
                    log.warning("No URLs found for '%s' — skipping.", search_for)
                    continue

                # ── Phase 2: scrape each URL ────────────────────────────────
                log.info("Phase 2: scraping %d places...", len(place_urls))
                business_list = BusinessList()

                for i, url in enumerate(place_urls, 1):
                    business = scrape_place_url(page, url, search_for)
                    if business:
                        added  = business_list.add(business)
                        status = "new" if added else "dup"
                        log.info(
                            "[%d/%d] (%s) %s | %s | %s",
                            i, len(place_urls), status,
                            business.name or "?",
                            business.business_type or "-",
                            business.phone_number  or "-",
                        )

                log.info("Unique businesses scraped: %d", len(business_list))
                if len(business_list) > 0:
                    business_list.save_to_excel(search_for)
                    business_list.save_to_csv(search_for)
                else:
                    log.warning("Nothing to save for: %s", search_for)

                if idx < len(search_list) - 1:
                    log.info("Pausing 2 s before next search...")
                    time.sleep(2)

        finally:
            browser.close()
            log.info("Browser closed.")


def main_programmatic(query: str, total=None, headless=True):
    """Called by the API instead of CLI."""
    business_list = BusinessList()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=headless,
            slow_mo=50,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
        )
        try:
            ctx = browser.new_context(
                locale="en-GB", viewport={"width": 1920, "height": 1080},
                user_agent=USER_AGENT, java_script_enabled=True
            )
            ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = ctx.new_page()
            page.set_default_timeout(PAGE_TIMEOUT)

            page.goto("https://www.google.com/maps", wait_until="domcontentloaded")
            time.sleep(3)
            dismiss_consent_dialog(page)
            search_on_maps(page, query)

            try:
                page.wait_for_selector(SEL["listing_links"], state="visible", timeout=15_000)
            except PlaywrightTimeoutError:
                if page.locator(SEL["name"]).count() > 0:
                    b = scrape_direct_place(page, query)
                    if b: business_list.add(b)
                return [asdict(b) for b in business_list.business_list]

            place_urls = collect_place_urls(page, total)
            for url in place_urls:
                b = scrape_place_url(page, url, query)
                if b: business_list.add(b)

        finally:
            browser.close()

    return [asdict(b) for b in business_list.business_list]

if __name__ == "__main__":
    main()