"""
services/extractors.py
======================
ITextExtractor  → TrafilaturaExtractor
IImageExtractor → PlaywrightImageExtractor
"""
from __future__ import annotations

from typing import List
from playwright.async_api import Page

import trafilatura

from app.core.interfaces import ITextExtractor, IImageExtractor
from app.core.logger import get_logger

log = get_logger("Extractor")


class TrafilaturaExtractor(ITextExtractor):
    """Clean, readable text from any HTML (no LLM needed)."""

    def extract(self, html: str) -> str:
        try:
            return trafilatura.extract(
                html,
                include_comments=False,
                include_tables=True,
                no_fallback=True,
                favor_precision=True,
            ) or ""
        except Exception as exc:
            log.error(f"Text extraction error: {exc}")
            return ""


class PlaywrightImageExtractor(IImageExtractor):
    """Extracts all image URLs from the live DOM via JavaScript evaluation."""

    async def extract_images(self, page: Page) -> List[str]:
        try:
            return await page.evaluate("""() => {
                const urls = new Set();
                document.querySelectorAll('img').forEach(img => {
                    if (img.srcset) {
                        img.srcset.split(',').forEach(s => {
                            const u = s.trim().split(' ')[0];
                            if (u) urls.add(u);
                        });
                    }
                    if (img.src)          urls.add(img.src);
                    if (img.dataset?.src) urls.add(img.dataset.src);
                });
                return [...urls].filter(
                    u => u.startsWith('http') && !u.endsWith('.svg')
                );
            }""")
        except Exception as exc:
            log.error(f"Image extraction error: {exc}")
            return []
