"""
services/site_profiler.py
=========================
Detects a website's niche, type, and locale using OpenAI.
Implements ISiteProfiler (SRP + DIP).
"""
from __future__ import annotations

from urllib.parse import urlparse

from app.core.interfaces import ISiteProfiler, SiteProfile
from app.core.logger import get_logger
from app.services.groq_client import chat_json

log = get_logger("SiteProfiler")

_SYSTEM = """You are a website classification expert.
Analyse the domain and homepage content snippet provided and return a JSON object with EXACTLY these keys:

{
  "site_type":              "<ecommerce|blog|news|portfolio|generic>",
  "niche":                  "<concise niche, e.g. organic spices Kerala India>",
  "locale":                 "<2-letter country code: in|bd|us|gb|au ...>",
  "language":               "<2-letter ISO 639-1: en|bn|hi|ta ...>",
  "blog_url_patterns":      ["<URL slug patterns for blog pages, e.g. /blog/, /article/>"],
  "product_url_patterns":   ["<URL slug patterns for product pages, e.g. /product/, /shop/>"],
  "extra_context":          "<1-2 sentence description of brand USP and target audience>"
}

Return ONLY the JSON object. No markdown. No explanation."""


class OpenAISiteProfiler(ISiteProfiler):
    """
    Uses GPT-4o-mini to intelligently profile any website from its
    homepage content. Gracefully falls back to defaults on failure.
    """

    async def profile(self, domain: str, homepage_text: str) -> SiteProfile:
        tld = (urlparse(f"https://{domain}").hostname or domain).split(".")[-1]
        locale_guess = {"in": "in", "bd": "bd", "uk": "gb", "au": "au"}.get(tld, "us")

        try:
            data = await chat_json(
                system=_SYSTEM,
                user=f"Domain: {domain}\n\nContent snippet:\n{homepage_text[:3500]}",
                max_tokens=400,
                temperature=0.1,
            )
            return SiteProfile(
                domain=domain,
                site_type=data.get("site_type", "generic"),
                niche=data.get("niche", "general"),
                locale=data.get("locale", locale_guess),
                language=data.get("language", "en"),
                blog_url_patterns=data.get("blog_url_patterns", []),
                product_url_patterns=data.get("product_url_patterns", []),
                extra_context=data.get("extra_context", ""),
            )
        except Exception as exc:
            log.warning(f"SiteProfiler failed ({exc}). Using defaults.")
            return SiteProfile(
                domain=domain,
                site_type="generic",
                niche="general",
                locale=locale_guess,
                language="en",
            )
