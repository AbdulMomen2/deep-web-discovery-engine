"""
services/blog_translator.py  — EnterpriseCrawler v5.0
=======================================================
Bangladesh Market Blog Writer — publish-ready output.
Uses GROQ_MODEL_BN (gpt-oss-20b) + GROQ_API_KEY_2 if set.
"""
from __future__ import annotations
import re
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.interfaces import IBlogTranslator, BlogPost
from app.core.logger import get_logger
from app.services.groq_client import chat

if TYPE_CHECKING:
    from app.core.interfaces import PromptBundle

log = get_logger("BlogLocalizer")

_SYSTEM = """\
আপনি বাংলাদেশের একজন দক্ষ content writer এবং copywriter।
আপনি যেকোনো বিষয়ে বাংলাদেশের পাঠকদের জন্য সুন্দর, প্রাঞ্জল বাংলা blog post লেখেন।

আপনার কাজ: ইংরেজি blog content-কে বাংলাদেশের পাঠকদের জন্য রূপান্তর করা।

━━━ বিষয়বস্তুর গঠন ━━━

প্রতিটি blog-এ এই অংশগুলো থাকবে:

১. ভূমিকা — পাঠককে আগ্রহী করুন, বাংলাদেশের সাথে সংযোগ তুলে ধরুন
২. ইতিহাস ও ঐতিহ্য — বিষয়টির পটভূমি, উৎপত্তি ও সাংস্কৃতিক গুরুত্ব
৩. গুণাগুণ ও বৈশিষ্ট্য — কেন এটি বিশেষ, স্বাস্থ্য ও রান্নার উপকারিতা
৪. বাংলাদেশের প্রেক্ষাপট — আমাদের রান্নাঘর ও দৈনন্দিন জীবনে ব্যবহার
৫. কেন ভালো মানের বেছে নেবেন — ভেজাল পণ্যের ক্ষতি, আসল পণ্যের সুবিধা
৬. পরিশেষে — পাঠককে উৎসাহিত করুন

━━━ লেখার ধরন ━━━

• অনুচ্ছেদ আকারে লিখুন — তালিকা বা নম্বর ব্যবহার করবেন না
• প্রতিটি অনুচ্ছেদে ৩-৫টি বাক্যে একটি সম্পূর্ণ বিষয় প্রকাশ করুন
• ## এবং ### দিয়ে অংশগুলো আলাদা করুন
• সহজ, প্রাঞ্জল বাংলা — কঠিন বা অপরিচিত শব্দ এড়িয়ে চলুন
• গল্পের মতো করে তথ্য উপস্থাপন করুন
• দেওয়া keywords স্বাভাবিকভাবে লেখার মধ্যে রাখুন

━━━ ভাষার নিয়ম ━━━

• সম্পূর্ণ বাংলায় লিখুন — ইংরেজি-বাংলা মিশিয়ে লিখবেন না
• "আপনি" form — বন্ধুত্বপূর্ণ ও সম্মানজনক
• এই শব্দগুলো বাংলায় রাখুন: organic, certified, delivery, online, fresh
• Brand ও সনদের নাম অপরিবর্তিত রাখুন: NPOP, BSTI, FSSAI, PGS-India
• title: ৬০ অক্ষরের মধ্যে, সহজবোধ্য ও আকর্ষণীয়
• excerpt: ২টি বাক্য — পাঠককে পড়তে আগ্রহী করবে
• সম্পূর্ণ blog লিখুন — মাঝপথে থামবেন না, <<<END>>> দিয়ে শেষ করুন

━━━ OUTPUT FORMAT ━━━
<<<TITLE>>>
[বাংলা title]
<<<EXCERPT>>>
[বাংলা excerpt — ২ বাক্য]
<<<BODY>>>
[সম্পূর্ণ বাংলা blog — অনুচ্ছেদ আকারে, ## subheadings সহ]
<<<END>>>"""


def _build_context(bundle: "PromptBundle | None") -> str:
    if not bundle:
        return ""
    bi = getattr(bundle, "_bilingual", {})
    if not bi:
        return ""
    # Only use word keywords — skip SQA queries (they contain BDT/price refs)
    word = [p["bn"] for p in bi.get("word", [])[:3] if p.get("bn")]
    if not word:
        return ""
    return "প্রাসঙ্গিক keywords: " + " | ".join(word)


def _trim_body(text: str, max_chars: int = 1200) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last_para = cut.rfind("\n\n")
    return cut[:last_para] if last_para > 600 else cut


def _parse_output(raw: str) -> dict:
    def extract(tag: str, next_tag: str) -> str:
        pattern = rf"<<<{tag}>>>(.*?)(?:<<<{next_tag}>>>|$)"
        m = re.search(pattern, raw, re.DOTALL)
        if m:
            text = m.group(1).strip()
            text = text.replace("\\n", "\n").replace("\\t", "\t")
            return text
        return ""
    return {
        "title_bn":   extract("TITLE",   "EXCERPT"),
        "excerpt_bn": extract("EXCERPT", "BODY"),
        "body_bn":    extract("BODY",    "END"),
    }


def _has_bengali(s: str) -> bool:
    return any("\u0980" <= c <= "\u09FF" for c in s)


class GroqBlogLocalizer(IBlogTranslator):
    async def translate_post(
        self,
        post: BlogPost,
        bundle: "PromptBundle | None" = None,
    ) -> BlogPost:
        ctx = _build_context(bundle)
        user_msg = ""
        if ctx:
            user_msg += f"{ctx}\n\n"
        user_msg += (
            f"TITLE: {post.card.title}\n"
            f"EXCERPT: {post.card.excerpt[:150]}\n\n"
            f"BODY:\n{_trim_body(post.body_text)}"
        )

        # Use second API key + faster model for localization
        use_second = bool(settings.GROQ_API_KEY_2)

        try:
            raw = await chat(
                system=_SYSTEM,
                user=user_msg,
                max_tokens=2000,
                temperature=0.45,
                json_mode=False,
                use_second_key=use_second,
                model=settings.GROQ_MODEL_BN,
            )

            data       = _parse_output(raw)
            title_bn   = data.get("title_bn",   "").strip()
            excerpt_bn = data.get("excerpt_bn", "").strip()
            body_bn    = data.get("body_bn",    "").strip()

            post.title_bn   = title_bn   if _has_bengali(title_bn)   else post.card.title
            post.excerpt_bn = excerpt_bn if _has_bengali(excerpt_bn) else post.card.excerpt
            post.body_bn    = body_bn    if _has_bengali(body_bn)    else post.body_text

            status = "OK" if _has_bengali(post.body_bn) else "FALLBACK"
            log.info(f"Localized ({status}) → {post.card.url}")

        except Exception as exc:
            log.error(f"Localization failed [{post.card.url}]: {exc}")
            post.title_bn   = post.card.title
            post.excerpt_bn = post.card.excerpt
            post.body_bn    = post.body_text

        return post
