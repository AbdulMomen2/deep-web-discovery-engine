"""
services/summarizer.py  — EnterpriseCrawler v5.0
=================================================
ISummarizer → GroqSummarizer

Summarizes any crawled text into ≤500 words.
Works for any site/niche — blog posts, product pages, articles.
Uses same Groq model as rest of the pipeline.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.core.logger import get_logger
from app.services.groq_client import chat

log = get_logger("Summarizer")

# ~150 tokens
_SYSTEM = """\
You are an expert content summarizer. Summarize the given page content \
into a clean English summary of no more than 600 words.

Rules:
- Write entirely in flowing paragraphs — no headings, no bullet points, no tables, no numbered lists
- Preserve ALL important facts: numbers, names, certifications, prices, specs, dates
- Convert any tables or lists from the original into natural paragraph prose
- Keep product names, brand names, and technical terms exactly as-is
- Do not add opinions or information not in the original
- No preamble like "Here is a summary" — start directly
- Maximum 600 words"""


def _trim_input(text: str, max_chars: int = 5000) -> str:
    """~1250 tokens — enough to capture tables and structured data."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last_para = cut.rfind("\n\n")
    return cut[:last_para] if last_para > 1000 else cut


class ISummarizer(ABC):
    @abstractmethod
    async def summarize(self, title: str, text: str) -> str: ...


class GroqSummarizer(ISummarizer):
    async def summarize(self, title: str, text: str) -> str:
        user_msg = f"TITLE: {title}\n\nCONTENT:\n{_trim_input(text)}"
        try:
            summary = await chat(
                system=_SYSTEM,
                user=user_msg,
                max_tokens=1400,
                temperature=0.3,
                json_mode=False,
            )
            log.info(f"Summarized: {title[:60]}")
            return summary.strip()
        except Exception as exc:
            log.error(f"Summarizer failed [{title[:60]}]: {exc}")
            return text[:2000]  # fallback: return truncated original
