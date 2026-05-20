import re
import logging
from urllib.parse import urljoin, urlparse, urlunparse
from bs4 import BeautifulSoup

from config import STRICT_PATH_KEYWORDS, REJECT_PATH_SEGMENTS, SOCIAL_DOMAINS, SITEMAP_LOCATIONS

log = logging.getLogger(__name__)

class IntelligentDiscovery:
    def __init__(self):
        pass

    def _normalize_url(self, base_url: str, href: str) -> str | None:
        """Edge-Case Fix: Cleans URLs, removes fragments, handles relative paths."""
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            return None

        # Create absolute URL
        absolute_url = urljoin(base_url, href)
        parsed = urlparse(absolute_url)

        # Must be the same domain (ignoring www.)
        base_domain = urlparse(base_url).netloc.replace("www.", "")
        target_domain = parsed.netloc.replace("www.", "")
        
        if base_domain != target_domain:
            return None

        # Clean URL: Remove fragments (#section) and normalize path
        clean_url = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))
        return clean_url.rstrip("/")

    def get_social_links(self, soup: BeautifulSoup) -> list:
        """Deep scan for social media, stripping tracking parameters."""
        socials = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].lower()
            if any(domain in href for domain in SOCIAL_DOMAINS):
                # Clean tracking params (e.g., facebook.com/company?mibextid=123 -> facebook.com/company)
                clean_href = href.split('?')[0].rstrip('/')
                socials.add(clean_href)
        return list(socials)

    def _score_link(self, url: str, text: str, category: str) -> int:
        """Semantic Scoring: Determines how likely a link is our target."""
        score = 0
        keywords = STRICT_PATH_KEYWORDS.get(category, [])
        url_lower = url.lower()
        text_lower = text.lower().strip()

        # Exact path segment match is the strongest indicator (e.g., /contact-us)
        path_segments = urlparse(url).path.lower().split('/')
        last_segment = path_segments[-1] if path_segments else ""

        for k in keywords:
            # High priority: Exact text match ("Contact Us")
            if k == text_lower:
                score += 15
            # Medium priority: Keyword in the URL path slug
            elif k == last_segment or k in last_segment.split('-'):
                score += 10
            # Low priority: Keyword somewhere in the URL or text
            elif k in url_lower:
                score += 5
            elif k in text_lower:
                score += 3
                
        return score

    def _fallback_sitemap_discovery(self, base_url: str) -> list[str]:
        """Fallback: If JS blocks us from seeing links, read the sitemap/robots.txt."""
        # Import here to avoid circular dependency
        from fetcher import fetch_html
        
        discovered = []
        domain = urlparse(base_url).netloc

        for loc in SITEMAP_LOCATIONS:
            try:
                map_url = urljoin(base_url, loc)
                content = fetch_html(map_url)
                if not content:
                    continue

                pattern = rf'https?://(?:www\.)?{domain.replace("www.", "")}[^\s<"]+'
                matches = re.findall(pattern, content)
                
                if matches:
                    log.info(f"[Discovery] Found {len(matches)} links via {loc}")
                    discovered.extend(matches)
                    break
            except Exception as e:
                log.debug(f"[Discovery] Sitemap error: {e}")

        return list(set(discovered))

    def find_lead_urls(self, soup: BeautifulSoup, base_url: str) -> dict:
        """Main engine: Finds, scores, and returns the best URLs per category."""
        candidates = {"about": [], "contact": [], "service": [], "job": []}
        seen_urls = set()

        # 1. Primary Extraction (HTML Tags)
        raw_links = []
        for a in soup.find_all("a", href=True):
            raw_links.append((a["href"], a.get_text(separator=" ", strip=True)))

        log.info(f"[Discovery] Found {len(raw_links)} raw links on homepage")

        # 2. Intelligence Fallback (If homepage is a thin splash screen)
        if len(raw_links) < 8:
            log.warning(f"[Discovery] Thin homepage detected ({len(raw_links)} links). Trying sitemap fallback...")
            sitemap_urls = self._fallback_sitemap_discovery(base_url)
            raw_links.extend([(u, "") for u in sitemap_urls])
            log.info(f"[Discovery] After sitemap: {len(raw_links)} total links")

        # 3. Processing and Scoring
        for href, text in raw_links:
            clean_url = self._normalize_url(base_url, href)
            if not clean_url or clean_url in seen_urls:
                continue
                
            path = urlparse(clean_url).path.lower()
            
            # Reject junk paths
            if any(reject in path for reject in REJECT_PATH_SEGMENTS):
                continue

            seen_urls.add(clean_url)

            # Score the link against all categories
            for cat in candidates.keys():
                score = self._score_link(clean_url, text, cat)
                if score > 0:
                    candidates[cat].append((score, clean_url))

        # 4. Sorting and Selection (Return Top 2 winners per category)
        final_urls = {}
        for cat, items in candidates.items():
            if items:
                items.sort(key=lambda x: x[0], reverse=True)
                final_urls[cat] = [item[1] for item in items[:2]]
            else:
                final_urls[cat] = []
                
        # Debug Logging
        total_found = sum(len(v) for v in final_urls.values())
        log.info(f"[Discovery] Categorized URLs: {dict((k, len(v)) for k, v in final_urls.items() if v)}")
        if total_found == 0:
            log.warning(f"[Discovery] No target URLs found! Check if keywords match site structure.")
            
        return final_urls

# Export a single instance
discoverer = IntelligentDiscovery()

def get_social_links(soup: BeautifulSoup) -> list:
    return discoverer.get_social_links(soup)

def find_lead_urls(soup: BeautifulSoup, base_url: str) -> dict:
    return discoverer.find_lead_urls(soup, base_url)