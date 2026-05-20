import socket
import logging
import random
import time
from urllib.parse import urlparse
import httpx

from config import USER_AGENTS, FETCH_TIMEOUT, MAX_RETRIES

log = logging.getLogger(__name__)

class UltimateFetcher:
    def __init__(self):
        pass # Stateless design to prevent cross-domain data leakage

    def _is_dns_resolved(self, url: str) -> bool:
        """Edge-Case Fix: Fail fast if the domain doesn't exist anymore."""
        domain = urlparse(url).netloc.split(':')[0] # Strip port if exists
        if not domain:
            return False
        try:
            # Quick 2-second timeout for DNS resolution
            socket.setdefaulttimeout(2.0)
            socket.getaddrinfo(domain, None)
            return True
        except socket.error:
            return False

    def _is_spa_framework(self, html_content: str) -> bool:
        """Detect if page is a Single Page Application that needs JS rendering."""
        from bs4 import BeautifulSoup
        
        content_lower = html_content.lower()
        
        # Check for SPA framework indicators
        spa_indicators = [
            '<app-root',           # Angular
            '<div id="root"',      # React
            '<div id="app"',       # Vue
            'ng-app',              # Angular 1.x
            'data-reactroot',      # React
            'v-cloak',             # Vue
        ]
        
        has_spa = any(indicator in content_lower for indicator in spa_indicators)
        
        if has_spa:
            # Check actual visible text content (not including scripts/styles)
            soup = BeautifulSoup(html_content, 'html.parser')
            # Remove scripts and styles before counting
            for tag in soup(['script', 'style']):
                tag.decompose()
            visible_text = soup.get_text(strip=True)
            
            log.debug(f"[Fetcher] SPA check: has_spa=True, visible_text={len(visible_text)} chars")
            
            # If SPA framework detected and very little visible content
            if len(visible_text) < 100:
                return True
        
        return False

    def _is_bot_blocked(self, status_code: int, html_content: str) -> bool:
        """Edge-Case Fix: Detect Cloudflare, Sucuri, or general bot blocking."""
        if status_code in [400, 401, 403, 406, 429, 503]:
            return True
        
        content_lower = html_content.lower()
        challenges = [
            "just a moment...", "cloudflare", "attention required!",
            "verify you are human", "enable javascript and cookies",
            "security check"
        ]
        if any(c in content_lower for c in challenges) and len(html_content) < 15000:
            return True
            
        return False

    def fetch(self, url: str) -> str | None:
        """Main entry point. Orchestrates the HTTP -> Browser fallback logic."""
        if not url.startswith("http"):
            url = f"https://{url}"

        # 1. DNS Pre-flight Check
        if not self._is_dns_resolved(url):
            log.warning(f"[Fetcher] DNS failed for {url}")
            return None

        html = None

        # 2. Fast HTTP/2 Fetch
        for attempt in range(MAX_RETRIES):
            try:
                html, status = self._fast_http_fetch(url)
                
                # Check if we got blocked
                if self._is_bot_blocked(status, html):
                    log.warning(f"[Fetcher] HTTP {status} blocked at {url}. Trying browser fallback...")
                    html = None
                    break
                
                # Check if it's a SPA that needs JS rendering
                if html and self._is_spa_framework(html):
                    log.info(f"[Fetcher] SPA framework detected at {url}. Using browser fallback...")
                    html = None
                    break
                
                # Success
                if html:
                    log.info(f"[Fetcher] ✓ HTTP fetch successful for {url} ({len(html)} chars)")
                    return html

            except httpx.TooManyRedirects:
                log.warning(f"[Fetcher] Redirect loop at {url}. Trying browser fallback...")
                break
            except (httpx.ConnectTimeout, httpx.ReadTimeout):
                log.debug(f"[Fetcher] Timeout attempt {attempt+1}/{MAX_RETRIES} for {url}")
            except Exception as e:
                log.debug(f"[Fetcher] HTTP error {type(e).__name__}: {e} for {url}")

        # 3. Slow Browser Fallback (If HTTP failed, timed out, or got blocked)
        if not html:
            log.info(f"[Fetcher] Attempting browser fallback for {url}")
            html = self._headless_browser_fetch(url)

        if not html:
            log.error(f"[Fetcher] ✖ Failed to retrieve {url} via any method")
            return None
        
        log.info(f"[Fetcher] ✓ Browser fetch successful for {url} ({len(html)} chars)")
        return html

    def _fast_http_fetch(self, url: str) -> tuple[str, int]:
        """Performs a lightweight, HTTP/2 capable request."""
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1"
        }

        # Context manager ensures socket is closed immediately after use
        with httpx.Client(
            http2=True,             # Looks more like a real browser
            verify=False,           # Ignore broken SSL certs
            follow_redirects=True, 
            timeout=FETCH_TIMEOUT
        ) as client:
            response = client.get(url, headers=headers)
            return response.text, response.status_code

    def _headless_browser_fetch(self, url: str) -> str | None:
        """Ultimate fallback: Uses a real Chromium browser to bypass JS challenges."""
        try:
            from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
        except ImportError:
            log.error("[Fetcher] Playwright not installed. Run: pip install playwright && playwright install chromium")
            return None

        playwright_instance = None
        browser = None
        
        try:
            playwright_instance = sync_playwright().start()
            browser = playwright_instance.chromium.launch(headless=True)
            
            context = browser.new_context(
                user_agent=random.choice(USER_AGENTS),
                viewport={'width': 1920, 'height': 1080},
                ignore_https_errors=True
            )
            
            page = context.new_page()
            
            # Block heavy resources to speed up
            page.route("**/*", lambda route: route.abort() 
                       if route.request.resource_type in ["image", "media", "font"] 
                       else route.continue_())

            log.info(f"[Fetcher] Rendering JS for {url}...")
            
            page.goto(url, wait_until="networkidle", timeout=FETCH_TIMEOUT * 1000)
            time.sleep(2)
            
            content = page.content()
            return content
            
        except PlaywrightTimeout:
            log.warning(f"[Fetcher] Browser timeout for {url}")
            return None
        except Exception as e:
            log.error(f"[Fetcher] Browser error: {e}")
            return None
        finally:
            if browser:
                browser.close()
            if playwright_instance:
                playwright_instance.stop()

# Export a single instance to be used by other files
fetcher = UltimateFetcher()

def fetch_html(url: str) -> str | None:
    return fetcher.fetch(url)