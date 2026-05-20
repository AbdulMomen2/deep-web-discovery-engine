"""
services/strategies.py  — EnterpriseCrawler v5.0
=================================================
Strategy 1 — TextOnlyStrategy   : text → text/<slug>.md
Strategy 2 — ImageOnlyStrategy  : images → gallery in text/
Strategy 3 — HybridStrategy     : text + images → text/<slug>.md
Strategy 4 — BlogOnlyStrategy   : ONLY blog posts:
    - Parses listing page → BlogCard list
    - Fetches each post → BlogPost
    - Optionally translates to Bengali
    - Generates bilingual prompts (Bangladesh-focused)
    - Saves card-style .md in blogs/ and blogs_bn/

SOLID:
  S — each strategy one job
  O — add new strategies without touching existing
  L — all interchangeable via ICrawlStrategy
  I — small focused interfaces
  D — BlogOnlyStrategy injects interfaces, not concretions
"""
from __future__ import annotations

import asyncio
from typing import List, Optional

from playwright.async_api import Page

from app.core.interfaces import (
    ICrawlStrategy,
    ITextExtractor,
    IImageExtractor,
    IStorageManager,
    IBlogParser,
    IBlogFetcher,
    IBlogTranslator,
    IPromptEngine,
    ISummarizer,
    BlogCard,
    CrawledPage,
    SiteProfile,
)
from app.core.logger import get_logger
from app.services.storage import LocalStorageManager

log = get_logger("Strategy")


# ─────────────────────────────────────────────────────────────
#  Shared helpers
# ─────────────────────────────────────────────────────────────

async def _get_links(page: Page) -> List[str]:
    return await page.evaluate(
        "Array.from(document.querySelectorAll('a[href]')).map(a => a.href)"
    )

async def _auto_scroll(page: Page) -> None:
    try:
        # 2 scrolls × 500ms = 1s (was 3 × 800ms = 2.4s)
        for _ in range(2):
            await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
            await page.wait_for_timeout(500)
        await page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────
#  Strategy 1 — Text Only
# ─────────────────────────────────────────────────────────────

class TextOnlyStrategy(ICrawlStrategy):
    """Extract plain text, save to text/<slug>.md. Optionally summarize."""

    def __init__(
        self,
        extractor: ITextExtractor,
        storage:   LocalStorageManager,
        summarizer: Optional[ISummarizer] = None,
        summarize:  bool = False,
    ) -> None:
        self._ext        = extractor
        self._storage    = storage
        self._summarizer = summarizer
        self._summarize  = summarize

    async def execute(self, page: Page, url: str) -> List[str]:
        html  = await page.content()
        title = await page.title()
        text  = self._ext.extract(html)
        if text:
            await self._storage.save_markdown(
                CrawledPage(url=url, title=title, raw_text=text)
            )
            if self._summarize and self._summarizer:
                summary = await self._summarizer.summarize(title, text)
                await self._storage.save_text_summary(url=url, title=title, summary=summary)
        return await _get_links(page)


# ─────────────────────────────────────────────────────────────
#  Strategy 2 — Image Only
# ─────────────────────────────────────────────────────────────

class ImageOnlyStrategy(ICrawlStrategy):
    """Download images, save gallery markdown. No translate, no prompts."""

    def __init__(self, img_ext: IImageExtractor, storage: IStorageManager) -> None:
        self._ext     = img_ext
        self._storage = storage

    async def execute(self, page: Page, url: str) -> List[str]:
        await _auto_scroll(page)
        title    = await page.title()
        img_urls = list(set(await self._ext.extract_images(page)))[:15]
        saved    = await asyncio.gather(*[self._storage.save_image(u) for u in img_urls])
        gallery  = (
            f"## 📸 Image Gallery\n\n"
            + "\n".join(f"![img](../images/{f})" for f in saved if f)
        )
        await self._storage.save_markdown(
            CrawledPage(url=url, title=f"Gallery: {title}", raw_text=gallery)
        )
        return await _get_links(page)


# ─────────────────────────────────────────────────────────────
#  Strategy 3 — Hybrid
# ─────────────────────────────────────────────────────────────

class HybridStrategy(ICrawlStrategy):
    """Text + images. Optionally summarize."""

    def __init__(
        self,
        text_ext:   ITextExtractor,
        img_ext:    IImageExtractor,
        storage:    LocalStorageManager,
        summarizer: Optional[ISummarizer] = None,
        summarize:  bool = False,
    ) -> None:
        self._text_ext   = text_ext
        self._img_ext    = img_ext
        self._storage    = storage
        self._summarizer = summarizer
        self._summarize  = summarize

    async def execute(self, page: Page, url: str) -> List[str]:
        await _auto_scroll(page)
        html  = await page.content()
        title = await page.title()
        text  = self._text_ext.extract(html)
        if text:
            img_urls = list(set(await self._img_ext.extract_images(page)))[:8]
            saved    = await asyncio.gather(*[self._storage.save_image(u) for u in img_urls])
            imgs     = [f for f in saved if f]
            gallery  = "\n\n## 📸 Images\n" + "\n".join(
                f"![img](../images/{f})" for f in imgs
            )
            await self._storage.save_markdown(
                CrawledPage(url=url, title=title,
                            raw_text=text + gallery, images=imgs)
            )
            if self._summarize and self._summarizer:
                summary = await self._summarizer.summarize(title, text)
                await self._storage.save_text_summary(url=url, title=title, summary=summary)
        return await _get_links(page)


# ─────────────────────────────────────────────────────────────
#  Strategy 4 — Blog Only  (main feature)
# ─────────────────────────────────────────────────────────────

class BlogOnlyStrategy(ICrawlStrategy):
    """
    Dedicated blog crawler pipeline:

    On a LISTING page (blog index):
      1. Parse BlogCards from the listing DOM
      2. Queue each blog post URL internally
      3. Return those URLs so crawler visits them next

    On a BLOG POST page:
      1. Fetch full BlogPost (text + images)
      2. [Optional] Translate to Bengali
      3. Generate bilingual prompts (Bangladesh market)
      4. Save card-style Markdown:
           blogs/<slug>.md       — English (with embedded JSON prompts)
           blogs_bn/<slug>_bn.md — Bengali  (same card layout, বাংলায়)

    Non-blog pages (product, generic) → skipped silently.
    """

    def __init__(
        self,
        storage:        LocalStorageManager,
        blog_parser:    IBlogParser,
        blog_fetcher:   IBlogFetcher,
        prompt_engine:  IPromptEngine,
        site_profile:   SiteProfile,
        translator:     Optional[IBlogTranslator] = None,
        translate:      bool = False,
    ) -> None:
        self._storage       = storage
        self._parser        = blog_parser
        self._fetcher       = blog_fetcher
        self._prompt_engine = prompt_engine
        self._profile       = site_profile
        self._translator    = translator
        self._translate     = translate
        self._processed: set = set()

    # ── ICrawlStrategy.execute ────────────────────────────────

    async def execute(self, page: Page, url: str) -> List[str]:
        await _auto_scroll(page)

        # ── Is this a LISTING page? ────────────────────────────
        cards = await self._parser.parse_listing(page)
        if cards:
            log.info(f"Listing page — {len(cards)} blog cards found: {url}")
            new_links = [c.url for c in cards if c.url not in self._processed]
            return new_links

        # ── Is this an individual BLOG POST? ──────────────────
        # Heuristic: has substantial text content and a single article
        html    = await page.content()
        is_post = self._looks_like_post(url, html)

        if is_post and url not in self._processed:
            self._processed.add(url)
            # Find the matching card (if any) — or build a minimal one
            card = BlogCard(url=url, title=await page.title(),
                            excerpt="", cover_img="")
            await self._process_post(page, card)

        return await _get_links(page)

    # ── private helpers ───────────────────────────────────────

    async def _process_post(self, page: Page, card: BlogCard) -> None:
        # Step 1 — Fetch post content
        post = await self._fetcher.fetch_post(page, card)
        if not post.body_text:
            log.warning(f"No body text — skipping {card.url}")
            return

        # Step 2 — Prompts
        bundle = await self._prompt_engine.generate(post, self._profile)

        # Step 3 — Translate/localize (optional)
        if self._translate and self._translator:
            await asyncio.sleep(2)
            post = await self._translator.translate_post(post, bundle)

        # Step 4 — Save blog markdown
        await self._storage.save_blog_post(post=post, bundle=bundle, translate=self._translate)
        log.info(f"[BlogOnly] Saved → {card.url}")

    @staticmethod
    def _looks_like_post(url: str, html: str) -> bool:
        import re
        # URL signals
        post_url = re.compile(
            r"/(blog|article|post|news|story|guide|insight|learn)s?/[^/]+/?$",
            re.I,
        )
        if post_url.search(url):
            return True
        # HTML signals
        signals = [
            r'<article[\s>]',
            r'class=["\'][^"\']*\b(post-content|entry-content|article-body)\b',
            r'<time[^>]+datetime',
            r'"@type"\s*:\s*"(BlogPosting|Article|NewsArticle)"',
        ]
        score = sum(1 for p in signals if re.search(p, html, re.I))
        return score >= 2
