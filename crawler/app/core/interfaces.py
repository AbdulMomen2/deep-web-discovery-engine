"""
core/interfaces.py  — EnterpriseCrawler v5.0
=============================================
All abstract contracts (ISP + DIP) and DTOs.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from playwright.async_api import Page


# ─────────────────────────────────────────────────────────────
#  DTOs
# ─────────────────────────────────────────────────────────────

@dataclass
class SiteProfile:
    domain:               str
    site_type:            str            # ecommerce|blog|news|portfolio|generic
    niche:                str
    locale:               str            # in|bd|us|gb
    language:             str            # en|bn|hi
    blog_url_patterns:    List[str] = field(default_factory=list)
    product_url_patterns: List[str] = field(default_factory=list)
    extra_context:        str = ""


@dataclass
class BlogCard:
    """
    One blog post as parsed from a listing page — mirrors the screenshot card.
    """
    url:        str
    title:      str
    excerpt:    str
    cover_img:  str          # absolute URL of the card image
    author:     str = "Unknown"
    date:       str = ""
    category:   str = ""


@dataclass
class BlogPost:
    """
    A fully fetched and parsed individual blog post.
    """
    card:         BlogCard
    body_text:    str                         # full article text
    body_images:  List[str] = field(default_factory=list)   # saved local filenames
    cover_saved:  str = ""                    # local filename of saved cover image
    # Translation fields
    title_bn:     str = ""
    excerpt_bn:   str = ""
    body_bn:      str = ""
    # Summary field
    summary:      str = ""


@dataclass
class PromptBundle:
    sqa_prompts:      List[str] = field(default_factory=list)
    word_prompts:     List[str] = field(default_factory=list)
    industry_prompts: List[str] = field(default_factory=list)


@dataclass
class CrawledPage:
    """Generic page for text/image/hybrid modes (no blog logic)."""
    url:       str
    title:     str
    raw_text:  str
    page_type: str = "page"
    images:    List[str] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────
#  Interfaces
# ─────────────────────────────────────────────────────────────

class ITextExtractor(ABC):
    @abstractmethod
    def extract(self, html: str) -> str: ...


class IImageExtractor(ABC):
    @abstractmethod
    async def extract_images(self, page: Page) -> List[str]: ...


class IStorageManager(ABC):
    @abstractmethod
    async def save_markdown(self, page: CrawledPage) -> None: ...
    @abstractmethod
    async def save_image(self, img_url: str) -> str: ...
    @abstractmethod
    async def save_json(self, filename: str, data: dict) -> None: ...


class IBlogParser(ABC):
    """Parse a blog listing page into a list of BlogCards."""
    @abstractmethod
    async def parse_listing(self, page: Page) -> List[BlogCard]: ...


class IBlogFetcher(ABC):
    """Fetch a single blog post page and return a BlogPost."""
    @abstractmethod
    async def fetch_post(self, page: Page, card: BlogCard) -> BlogPost: ...


class IBlogTranslator(ABC):
    """Localize BlogPost fields to Bengali using prompt context."""
    @abstractmethod
    async def translate_post(self, post: BlogPost, bundle: "PromptBundle | None" = None) -> BlogPost: ...


class ISummarizer(ABC):
    """Summarize text into ≤500 words."""
    @abstractmethod
    async def summarize(self, title: str, text: str) -> str: ...


class IPageClassifier(ABC):
    @abstractmethod
    def classify(self, url: str, html: str) -> str: ...


class ISiteProfiler(ABC):
    @abstractmethod
    async def profile(self, domain: str, homepage_text: str) -> SiteProfile: ...


class IPromptEngine(ABC):
    @abstractmethod
    async def generate(self, post: BlogPost, profile: SiteProfile) -> PromptBundle: ...


class ICrawlStrategy(ABC):
    @abstractmethod
    async def execute(self, page: Page, url: str) -> List[str]: ...
