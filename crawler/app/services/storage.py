"""
services/storage.py  — EnterpriseCrawler v5.0
==============================================
LocalStorageManager

Output layout per domain:
  CRAWL_DIR/<domain>/
    ├── text/    ← <slug>.md   (text/image/hybrid modes — plain)
    ├── images/  ← downloaded images
    ├── blogs/   ← <slug>.md   (ONE per blog post — card + full content)
    │             screenshot-card style, with embedded JSON prompts at bottom
    └── blogs_bn/← <slug>.md  (Bengali translated version — same card layout)
"""
from __future__ import annotations

import asyncio
import os, re, json, aiofiles, aiohttp
from datetime import datetime
from typing import Optional

from app.core.config import settings
from app.core.interfaces import (
    IStorageManager, CrawledPage, BlogPost, PromptBundle
)
from app.core.logger import get_logger

log = get_logger("Storage")

_PROMPT_LABELS = {
    "sqa":      ("🔍 SQA — Search Queries",        "অনুসন্ধান কোয়েরি"),
    "word":     ("📝 WORD — SEO Keywords",          "SEO কীওয়ার্ড"),
    "industry": ("🏭 INDUSTRY — B2B Prompts",       "পেশাদার / B2B প্রম্পট"),
}


def _safe(text: str, n: int = 100) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", text)[:n]


class LocalStorageManager(IStorageManager):

    def __init__(self, domain: str) -> None:
        self.domain = domain
        base = os.path.join(settings.CRAWL_DIR, _safe(domain))
        self.text_dir    = os.path.join(base, "text")
        self.images_dir  = os.path.join(base, "images")
        self.blogs_dir   = os.path.join(base, "blogs")
        self.blogs_bn_dir= os.path.join(base, "blogs_bn")
        self.summary_dir = os.path.join(base, "summarized")
        for d in (self.text_dir, self.images_dir, self.blogs_dir, self.blogs_bn_dir, self.summary_dir):
            os.makedirs(d, exist_ok=True)

    # ── helpers ────────────────────────────────────────────────

    def _slug(self, url: str, n: int = 100) -> str:
        s = url.replace("https://", "").replace("http://", "")
        return _safe(s, n)

    def json_name_for(self, url: str) -> str:
        return self._slug(url) + ".md"

    # ── IStorageManager ────────────────────────────────────────

    async def save_markdown(self, page: CrawledPage) -> None:
        """Plain markdown for text/image/hybrid modes. Skips if already exists."""
        path = os.path.join(self.text_dir, self._slug(page.url) + ".md")
        if os.path.exists(path):
            log.debug(f"SKIP (exists) → text/{self._slug(page.url)}.md")
            return
        now  = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        body = (
            f"# {page.title}\n\n"
            f"**URL:** {page.url}  \n"
            f"**Crawled:** {now}\n\n"
            f"---\n\n{page.raw_text}\n"
        )
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(body)
        log.info(f"TEXT  → text/{self._slug(page.url)}.md")

    async def save_image(self, img_url: str) -> str:
        if not img_url.startswith("http"):
            return ""
        fname = f"img_{_safe(img_url)[-40:]}.jpg"
        path  = os.path.join(self.images_dir, fname)
        if os.path.exists(path):
            return fname
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(img_url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status == 200:
                        async with aiofiles.open(path, "wb") as f:
                            await f.write(await r.read())
                        return fname
        except Exception:
            pass
        return ""

    async def save_json(self, filename: str, data: dict) -> None:
        path = os.path.join(self.blogs_dir, filename)
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(json.dumps(data, ensure_ascii=False, indent=2))

    async def save_summary(self, post: BlogPost) -> None:
        """Save summarized version → summarized/<slug>.md"""
        slug = self._slug(post.card.url)
        path = os.path.join(self.summary_dir, slug + "_summary.md")
        now  = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        content = (
            f"---\n"
            f'title: "{post.card.title}"\n'
            f"url: {post.card.url}\n"
            f"generated: {now}\n"
            f"type: summary\n"
            f"---\n\n"
            f"# {post.card.title}\n\n"
            f"> 🔗 [Original Article]({post.card.url})\n\n"
            f"---\n\n"
            f"{post.summary.strip()}\n"
        )
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(content)
        log.info(f"SUMMARY → summarized/{slug}_summary.md")

    async def save_text_summary(self, url: str, title: str, summary: str) -> None:
        """Save summary of a text/hybrid page → summarized/<slug>_summary.md"""
        slug = self._slug(url)
        path = os.path.join(self.summary_dir, slug + "_summary.md")
        if os.path.exists(path):
            log.debug(f"SKIP (exists) → summarized/{slug}_summary.md")
            return
        now  = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        content = (
            f"---\n"
            f'title: "{title}"\n'
            f"url: {url}\n"
            f"generated: {now}\n"
            f"type: summary\n"
            f"---\n\n"
            f"# {title}\n\n"
            f"> 🔗 [Original Page]({url})\n\n"
            f"---\n\n"
            f"{summary.strip()}\n"
        )
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(content)
        log.info(f"SUMMARY → summarized/{slug}_summary.md")

    # ── Blog post save (main deliverable) ─────────────────────

    async def save_blog_post(
        self,
        post:      BlogPost,
        bundle:    Optional[PromptBundle] = None,
        translate: bool = False,
    ) -> None:
        """
        Save a blog post as a card-style Markdown file.

        English version  → blogs/<slug>.md
        Bengali version  → blogs_bn/<slug>.md  (if translate=True)

        Both files have the SAME card layout (mirrors the screenshot).
        Prompt JSON is embedded at the bottom of the English file.
        """
        slug = self._slug(post.card.url)

        # Download cover + body images all at once (parallel)
        all_urls   = ([post.card.cover_img] if post.card.cover_img else []) + post.body_images
        all_fnames = await asyncio.gather(*[self.save_image(u) for u in all_urls])

        cover_fname = all_fnames[0] if post.card.cover_img else ""
        body_fnames = list(filter(None, all_fnames[1 if post.card.cover_img else 0:]))
        post.body_images = body_fnames
        post.cover_saved = cover_fname

        # ── English blog file ─────────────────────────────────
        en_md = self._render_blog_md(post, bundle=bundle, lang="en")
        en_path = os.path.join(self.blogs_dir, slug + ".md")
        async with aiofiles.open(en_path, "w", encoding="utf-8") as f:
            await f.write(en_md)
        log.info(f"BLOG  → blogs/{slug}.md")

        # ── Bengali blog file (if requested) ──────────────────
        if translate:
            bn_md = self._render_blog_md(post, bundle=bundle, lang="bn")
            bn_path = os.path.join(self.blogs_bn_dir, slug + "_bn.md")
            async with aiofiles.open(bn_path, "w", encoding="utf-8") as f:
                await f.write(bn_md)
            log.info(f"BLOG  → blogs_bn/{slug}_bn.md")

    # ── rendering ──────────────────────────────────────────────

    def _render_blog_md(
        self,
        post:   BlogPost,
        lang:   str,
        bundle: Optional[PromptBundle] = None,
    ) -> str:
        c     = post.card
        now   = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        is_bn = (lang == "bn")

        title   = post.title_bn   if is_bn and post.title_bn   else c.title
        excerpt = post.excerpt_bn if is_bn and post.excerpt_bn else c.excerpt
        body    = post.body_bn    if is_bn and post.body_bn    else post.body_text

        cover_rel  = f"../images/{post.cover_saved}" if post.cover_saved else ""
        lang_label = "বাংলা — বাংলাদেশ সংস্করণ" if is_bn else "English"
        flag       = "🇧🇩" if is_bn else "🌿"

        # ── Frontmatter ───────────────────────────────────────
        lines = [
            "---",
            f'title: "{title}"',
            f"url: {c.url}",
            f"date: {c.date or now[:10]}",
            f"language: {lang_label}",
            f"market: {'Bangladesh (BD)' if is_bn else 'India (IN)'}",
            f"generated: {now}",
            "---",
            "",
            f"# {flag} {title}",
            "",
        ]

        # ── Cover image ───────────────────────────────────────
        if cover_rel:
            lines += [f"![{title}]({cover_rel})", ""]

        # ── Meta bar (only if meaningful data exists) ─────────
        meta = []
        if c.author and c.author.lower() != "unknown": meta.append(f"👤 **{c.author}**")
        if c.date:    meta.append(f"📅 {c.date}")
        if c.category and c.category.lower() != "blog": meta.append(f"🏷️ {c.category}")
        if meta:
            lines += [" &nbsp;·&nbsp; ".join(meta), ""]

        # ── Excerpt callout ───────────────────────────────────
        lines += [f"> **{excerpt}**", "", "---", ""]

        # ── Body ──────────────────────────────────────────────
        # Fix any literal \n that model may have output
        clean_body = body.strip().replace("\\n", "\n").replace("\\t", "\t")
        lines += [clean_body, ""]

        # ── Inline body images ────────────────────────────────
        if post.body_images:
            lines += ["", "---", "### 📸 Images", ""]
            for fname in post.body_images:
                lines.append(f"![](../images/{fname})")
            lines.append("")

        # ── Source link ───────────────────────────────────────
        lines += [
            "---",
            f"> 🔗 [Original Article]({c.url})",
            "",
        ]

        return "\n".join(lines)


def _esc(text: str) -> str:
    """Escape pipe characters for Markdown tables."""
    return text.replace("|", "\\|")


def _render_prompts(bundle: PromptBundle) -> list:
    """Render bilingual prompt tables at the bottom of the EN blog file."""
    bilingual = getattr(bundle, "_bilingual", {})
    if not any(bilingual.get(k) for k in ("sqa", "word", "industry")):
        return []

    lines = [
        "",
        "---",
        "",
        "## 🎯 AI-Generated Market Prompts",
        "",
        "> *Bangladesh market — bilingual (English + বাংলা)*",
        "",
    ]

    for key, (en_label, bn_label) in _PROMPT_LABELS.items():
        items = bilingual.get(key, [])
        if not items:
            continue
        lines += [
            f"### {en_label}",
            f"*{bn_label}*",
            "",
            "| # | 🇬🇧 English | 🇧🇩 বাংলা |",
            "|:-:|------------|---------|",
        ]
        for i, item in enumerate(items, 1):
            en = _esc(str(item.get("en", "")))
            bn = _esc(str(item.get("bn", "")))
            lines.append(f"| {i} | {en} | {bn} |")
        lines += ["", ""]

    return lines
