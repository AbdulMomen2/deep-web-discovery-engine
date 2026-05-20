
from __future__ import annotations
import json
import re
from pathlib import Path

from app.core.interfaces import IPromptEngine, BlogPost, SiteProfile, PromptBundle
from app.core.logger import get_logger
from app.services.groq_client import chat

log = get_logger("PromptEngine")

# ── Load SEO rules from JSON ──────────────────────────────────────
_RULES_PATH = Path(__file__).parent / "seo_rules.json"

def _load_rules() -> dict:
    try:
        return json.loads(_RULES_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        log.warning(f"seo_rules.json load failed: {e} — using defaults")
        return {
            "company_name": "",
            "niche": "general",
            "target_market": "Bangladesh",
            "target_cities": ["Dhaka", "Chittagong", "Sylhet"],
            "currency": "BDT",
            "origin": "",
            "do_not_translate": ["BSTI", "FSSAI", "NPOP"],
        }


def _build_system(rules: dict) -> str:
    company   = rules.get("company_name", "")
    cities    = ", ".join(rules.get("target_cities", ["Dhaka", "Chittagong"]))
    currency  = rules.get("currency", "BDT")
    origin    = rules.get("origin", "")
    no_trans  = ", ".join(rules.get("do_not_translate", []))

    sqa_must  = rules.get("sqa_rules", {}).get("must_include", [])
    sqa_mix   = rules.get("sqa_rules", {}).get("query_mix", "1 info+1 nav+3 transactional")
    word_trust= rules.get("word_rules", {}).get("trust_signals", [])
    word_bd   = rules.get("word_rules", {}).get("bd_angle", [])
    ind_topics= rules.get("industry_rules", {}).get("cover_topics", [])

    company_line = f"Company: {company} | " if company else ""
    origin_line  = f"Origin: {origin} | " if origin else ""

    return f"""\
You are a Bangladesh e-commerce SEO expert. {company_line}{origin_line}Market: Bangladesh.
Generate prompts for any blog post. Output in this EXACT format (5 items each, EN+BN):

<<<SQA>>>
en: [query] | bn: [বাংলা query]
en: [query] | bn: [বাংলা query]
en: [query] | bn: [বাংলা query]
en: [query] | bn: [বাংলা query]
en: [query] | bn: [বাংলা query]
<<<WORD>>>
en: [keyword phrase] | bn: [বাংলা keyword]
en: [keyword phrase] | bn: [বাংলা keyword]
en: [keyword phrase] | bn: [বাংলা keyword]
en: [keyword phrase] | bn: [বাংলা keyword]
en: [keyword phrase] | bn: [বাংলা keyword]
<<<INDUSTRY>>>
en: [B2B prompt] | bn: [বাংলা B2B prompt]
en: [B2B prompt] | bn: [বাংলা B2B prompt]
en: [B2B prompt] | bn: [বাংলা B2B prompt]
en: [B2B prompt] | bn: [বাংলা B2B prompt]
en: [B2B prompt] | bn: [বাংলা B2B prompt]
<<<END>>>

SQA rules: {sqa_mix}. Must include: {", ".join(sqa_must[:3])}. Cities: {cities}. Currency: {currency}.
WORD rules: 3-5 word noun-phrases. Trust signals: {", ".join(word_trust[:4])}. BD angle: {", ".join(word_bd[:3])}.
INDUSTRY rules: B2B/importer prompts. Cover: {", ".join(ind_topics[:3])}. Formal tone.
Never translate: {no_trans}."""


def _build_user_msg(post: BlogPost, profile: SiteProfile) -> str:
    return (
        f"SITE: {profile.domain} | NICHE: {profile.niche} | MARKET: Bangladesh\n"
        f"TITLE: {post.card.title}\n"
        f"BODY: {post.body_text[:350].strip()}"
    )


def _parse_prompts(raw: str) -> dict:
    def extract_section(tag: str, next_tag: str) -> list:
        pattern = rf"<<<{tag}>>>(.*?)(?:<<<{next_tag}>>>|$)"
        m = re.search(pattern, raw, re.DOTALL)
        if not m:
            return []
        items = []
        for line in m.group(1).strip().splitlines():
            line = line.strip()
            if not line.startswith("en:"):
                continue
            parts = line.split(" | bn: ", 1)
            en = parts[0].replace("en:", "").strip()
            bn = parts[1].strip() if len(parts) > 1 else ""
            if en:
                items.append({"en": en, "bn": bn})
        return items

    return {
        "sqa":      extract_section("SQA",      "WORD"),
        "word":     extract_section("WORD",     "INDUSTRY"),
        "industry": extract_section("INDUSTRY", "END"),
    }


class GroqPromptEngine(IPromptEngine):
    def __init__(self):
        self._rules  = _load_rules()
        self._system = _build_system(self._rules)

    async def generate(self, post: BlogPost, profile: SiteProfile) -> PromptBundle:
        try:
            raw = await chat(
                system=self._system,
                user=_build_user_msg(post, profile),
                max_tokens=800,
                temperature=0.4,
                json_mode=False,
            )
            data     = _parse_prompts(raw)
            sqa      = data.get("sqa",      [])
            word     = data.get("word",     [])
            industry = data.get("industry", [])

            bundle = PromptBundle(
                sqa_prompts      = [p["en"] for p in sqa      if p.get("en")],
                word_prompts     = [p["en"] for p in word     if p.get("en")],
                industry_prompts = [p["en"] for p in industry if p.get("en")],
            )
            bundle._bilingual = {"sqa": sqa, "word": word, "industry": industry}  # type: ignore[attr-defined]
            log.info(
                f"Prompts OK sqa={len(bundle.sqa_prompts)} "
                f"word={len(bundle.word_prompts)} "
                f"ind={len(bundle.industry_prompts)}"
            )
            return bundle

        except Exception as exc:
            log.error(f"PromptEngine failed [{post.card.url}]: {exc}")
            return PromptBundle()
