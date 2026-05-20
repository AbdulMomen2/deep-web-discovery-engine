"""
services/page_classifier.py
============================
Classifies a URL+HTML into: blog | product | page | unknown
Using URL patterns first, then HTML signal scoring (no LLM needed here).
Implements IPageClassifier (SRP).
"""
from __future__ import annotations

import re
from app.core.interfaces import IPageClassifier
from app.core.logger import get_logger

log = get_logger("PageClassifier")

_BLOG_URL = re.compile(
    r"/(blog|article|post|news|story|guide|insight|learn|journal|"
    r"tips?|resource|update|announcement|case-studies?)(/|$)",
    re.I,
)
_PRODUCT_URL = re.compile(
    r"/(product|item|shop|store|buy|catalogue|catalog|collection|listing)s?(/|$)",
    re.I,
)

_BLOG_HTML = [
    r"<article[\s>]",
    r'class=["\'][^"\']*\b(post|article|blog|entry|content-body)\b',
    r"<time[^>]+datetime",
    r'rel=["\']author["\']',
    r'class=["\'][^"\']*\b(byline|author-name|post-meta)\b',
]
_PRODUCT_HTML = [
    r'class=["\'][^"\']*\b(single-product|woocommerce-product|product-detail)\b',
    r'itemprop=["\']price["\']',
    r'class=["\'][^"\']*\badd.to.cart\b',
    r'"@type"\s*:\s*"Product"',
    r'class=["\'][^"\']*\b(product-title|product-price|product-description)\b',
]


class RegexPageClassifier(IPageClassifier):
    """
    Fast, zero-cost classifier.
    URL slug → HTML signal scoring → fallback.
    Open/Closed: add new patterns in the module-level lists.
    """

    def classify(self, url: str, html: str) -> str:
        url_l = url.lower()

        if _BLOG_URL.search(url_l):
            log.debug(f"blog  ← URL pattern  {url}")
            return "blog"

        if _PRODUCT_URL.search(url_l):
            log.debug(f"product ← URL pattern  {url}")
            return "product"

        blog_score    = sum(1 for p in _BLOG_HTML    if re.search(p, html, re.I))
        product_score = sum(1 for p in _PRODUCT_HTML if re.search(p, html, re.I))

        if product_score >= 2:
            log.debug(f"product ← HTML ({product_score}) {url}")
            return "product"
        if blog_score >= 2:
            log.debug(f"blog ← HTML ({blog_score}) {url}")
            return "blog"

        return "page"
