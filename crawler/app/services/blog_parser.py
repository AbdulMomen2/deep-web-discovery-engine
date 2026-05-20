"""
services/blog_parser.py  — EnterpriseCrawler v5.0
===================================================
IBlogParser  → PlaywrightBlogParser
  Parses a blog listing page (like "Stories from the Spice Hills")
  into a list of BlogCard DTOs.

IBlogFetcher → PlaywrightBlogFetcher
  Fetches an individual blog post and returns a BlogPost DTO.

No LLM needed — pure DOM parsing via Playwright JS evaluation.
"""
from __future__ import annotations

import re
from typing import List

from playwright.async_api import Page

from app.core.interfaces import IBlogParser, IBlogFetcher, BlogCard, BlogPost
from app.core.logger import get_logger

import trafilatura

log = get_logger("BlogParser")


class PlaywrightBlogParser(IBlogParser):
    """
    Extracts blog cards from any listing page using broad CSS selectors.
    Targets common patterns: article cards, .post, .blog-post, WP/Ghost themes.
    Works with wayanadcraft.com and most blog platforms.
    """

    async def parse_listing(self, page: Page) -> List[BlogCard]:
        raw = await page.evaluate("""() => {
            const cards = [];

            // Candidate selectors — ordered from most to least specific
            const selectors = [
                'article',
                '.post-card', '.blog-card', '.entry', '.post',
                '[class*="blog-post"]', '[class*="post-item"]',
                '[class*="article-card"]', '[class*="news-item"]',
                'li.post', 'div.post',
            ];

            let items = [];
            for (const sel of selectors) {
                const found = Array.from(document.querySelectorAll(sel));
                if (found.length >= 2) { items = found; break; }
            }

            // Fallback: any <a> containing an <img> and a heading
            if (items.length === 0) {
                items = Array.from(document.querySelectorAll('a')).filter(a =>
                    a.querySelector('img') && a.querySelector('h1,h2,h3,h4')
                );
            }

            items.forEach(el => {
                // ── URL ──────────────────────────────────────────────
                let url = '';
                const link = el.tagName === 'A' ? el : el.querySelector('a[href]');
                if (link) url = link.href;
                if (!url || url.startsWith('#') || url.startsWith('javascript')) return;

                // ── Title ─────────────────────────────────────────────
                const hEl = el.querySelector('h1,h2,h3,h4');
                const title = hEl ? hEl.innerText.trim() : '';
                if (!title) return;

                // ── Excerpt ───────────────────────────────────────────
                const pEls = Array.from(el.querySelectorAll('p'));
                const excerpt = pEls.map(p => p.innerText.trim()).filter(t => t.length > 20)[0] || '';

                // ── Cover image ───────────────────────────────────────
                const img = el.querySelector('img');
                let cover = img ? (img.dataset.src || img.src || '') : '';
                // Skip SVG/placeholder data URIs
                if (cover.startsWith('data:')) cover = '';

                // ── Author ────────────────────────────────────────────
                const authorEl = el.querySelector(
                    '[class*="author"], [rel="author"], .byline, .meta-author'
                );
                const author = authorEl ? authorEl.innerText.trim() : 'Wayanadcraft Team';

                // ── Date ──────────────────────────────────────────────
                const timeEl = el.querySelector('time, [class*="date"], [class*="time"]');
                const date = timeEl
                    ? (timeEl.getAttribute('datetime') || timeEl.innerText.trim())
                    : '';

                // ── Category ──────────────────────────────────────────
                const catEl = el.querySelector('[class*="category"], [class*="tag"], [rel="category"]');
                const category = catEl ? catEl.innerText.trim() : '';

                cards.push({ url, title, excerpt, cover, author, date, category });
            });

            // Deduplicate by URL
            const seen = new Set();
            return cards.filter(c => {
                if (!c.url || seen.has(c.url)) return false;
                seen.add(c.url);
                return true;
            });
        }""")

        cards = []
        for r in (raw or []):
            cards.append(BlogCard(
                url      = r.get("url", ""),
                title    = r.get("title", ""),
                excerpt  = r.get("excerpt", ""),
                cover_img= r.get("cover", ""),
                author   = r.get("author", "Wayanadcraft Team"),
                date     = r.get("date", ""),
                category = r.get("category", ""),
            ))
        log.info(f"Parsed {len(cards)} blog cards from listing page")
        return cards


class PlaywrightBlogFetcher(IBlogFetcher):
    """
    Navigates to a blog post URL and extracts the full content.
    Uses trafilatura for clean body text and Playwright for images.
    """

    async def fetch_post(self, page: Page, card: BlogCard) -> BlogPost:
        html       = await page.content()
        body_text  = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            favor_precision=True,
        ) or ""

        # Get all content images (not nav/footer)
        body_img_urls: list = await page.evaluate("""() => {
            const main = document.querySelector(
                'article, main, [class*="post-content"], [class*="entry-content"]'
            ) || document.body;
            return Array.from(main.querySelectorAll('img'))
                .map(i => i.dataset.src || i.src || '')
                .filter(u => u.startsWith('http') && !u.endsWith('.svg'));
        }""")

        return BlogPost(
            card        = card,
            body_text   = body_text,
            body_images = list(set(body_img_urls))[:8],
        )
