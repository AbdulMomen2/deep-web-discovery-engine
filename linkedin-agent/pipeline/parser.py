"""LLM-based parser: converts raw LinkedIn innerText into structured fields.

This is the ONLY place an LLM is used in the pipeline.
It runs once per profile/job — not once per tool call.

The parser uses gpt-4o-mini (cheap, fast) with structured output
to extract specific fields from the raw scraped text.
Token cost per profile: ~500–1500 tokens total (input + output).

Token usage is recorded via pipeline.token_tracker.tracker.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from pipeline.token_tracker import tracker as _tracker

logger = logging.getLogger(__name__)

# Lazy LLM cache keyed by model name
_llm_cache: dict[str, Any] = {}


def _get_llm(model: str | None = None):
    from langchain_openai import ChatOpenAI
    m = model or os.environ.get("OPENAI_PARSE_MODEL", "gpt-4o-mini")
    if m not in _llm_cache:
        _llm_cache[m] = ChatOpenAI(model=m, temperature=0)
    return _llm_cache[m], m


_PERSON_PROMPT = """Extract ALL available structured data from this raw LinkedIn profile text.
Return ONLY valid JSON matching this schema exactly:

{{
  "name": "full name or null",
  "headline": "current title/headline or null",
  "location": "city, country or null",
  "about": "full summary text or null",
  "current_company": "current employer name or null",
  "current_title": "current job title or null",
  "profile_url": "LinkedIn profile URL or null",
  "website": "personal/company website URL or null",
  "email": "email if visible or null",
  "phone": "phone if visible or null",
  "connections": "number as string or null",
  "followers": "follower count as string or null",
  "posts_count": "number of posts visible or null",
  "experience": [
    {{
      "title": "job title",
      "company": "company name",
      "location": "location or null",
      "start_date": "start date or null",
      "end_date": "end date or 'Present'",
      "duration": "duration string or null",
      "description": "role description or null",
      "employment_type": "full-time/part-time/contract/freelance or null"
    }}
  ],
  "education": [
    {{
      "school": "institution name",
      "degree": "degree type or null",
      "field": "field of study or null",
      "start_year": "year or null",
      "end_year": "year or null",
      "grade": "GPA or grade or null",
      "activities": "activities/societies or null"
    }}
  ],
  "skills": ["skill1", "skill2"],
  "certifications": [
    {{
      "name": "certification name",
      "issuer": "issuing organization or null",
      "issued_date": "date or null",
      "expiry_date": "date or null",
      "credential_id": "ID or null"
    }}
  ],
  "languages": [
    {{
      "language": "language name",
      "proficiency": "proficiency level or null"
    }}
  ],
  "volunteer": [
    {{
      "role": "role title",
      "organization": "org name",
      "duration": "duration or null",
      "cause": "cause area or null"
    }}
  ],
  "awards": ["award1", "award2"],
  "publications": [
    {{
      "title": "publication title",
      "publisher": "publisher or null",
      "date": "date or null",
      "url": "URL or null"
    }}
  ],
  "projects": [
    {{
      "name": "project name",
      "description": "description or null",
      "url": "URL or null",
      "date": "date or null"
    }}
  ],
  "recommendations_received": [
    {{
      "from_name": "recommender name",
      "from_title": "recommender title or null",
      "text": "recommendation text (max 200 chars) or null",
      "date": "date or null"
    }}
  ],
  "open_to_work": true or false,
  "services": ["service1", "service2"],
  "top_skills": ["skill1", "skill2"]
}}

Rules:
- Extract ALL entries found, do not truncate lists
- Use null for missing fields, never omit keys
- For experience, include ALL roles (current and past)
- For education, include ALL institutions

Raw text:
{text}"""


_JOB_PROMPT = """Extract ALL structured data from this raw LinkedIn job posting text.
Return ONLY valid JSON matching this schema exactly:

{{
  "title": "job title or null",
  "company": "company name or null",
  "company_url": "company LinkedIn URL or null",
  "location": "location or null",
  "work_type": "remote/hybrid/on-site or null",
  "employment_type": "full-time/part-time/contract/internship or null",
  "posted_date": "when posted or null",
  "applicants": "number of applicants or null",
  "salary": "salary range if shown or null",
  "seniority_level": "entry/mid/senior/director/executive or null",
  "industry": "industry or null",
  "job_function": "job function or null",
  "description": "full job description or null",
  "requirements": ["requirement1", "requirement2"],
  "nice_to_have": ["nice to have skill1"],
  "benefits": ["benefit1", "benefit2"],
  "skills_mentioned": ["skill1", "skill2"],
  "easy_apply": true or false,
  "hiring_manager": "name if shown or null",
  "referral_available": true or false
}}

Raw text:
{text}"""


_COMPANY_PROMPT = """Extract ALL structured data from this raw LinkedIn company page text.
Return ONLY valid JSON matching this schema exactly:

{{
  "name": "company name or null",
  "tagline": "tagline or null",
  "industry": "industry or null",
  "size": "employee count range or null",
  "headquarters": "location or null",
  "founded": "year or null",
  "website": "URL or null",
  "linkedin_url": "LinkedIn company URL or null",
  "about": "full description or null",
  "specialties": ["specialty1", "specialty2"],
  "followers": "follower count or null",
  "company_type": "public/private/non-profit/government or null",
  "stock_symbol": "ticker if public or null",
  "affiliated_pages": ["subsidiary or related company name"],
  "locations": [
    {{
      "address": "full address or null",
      "is_headquarters": true or false
    }}
  ],
  "recent_updates": ["brief description of recent post/update"]
}}

Raw text:
{text}"""


async def parse_person(
    raw_sections: dict[str, str],
    model: str | None = None,
) -> dict[str, Any]:
    """Parse raw person profile sections into structured fields."""
    combined = "\n\n---\n\n".join(
        f"[{section.upper()}]\n{text}"
        for section, text in raw_sections.items()
        if text and len(text.strip()) > 10
    )
    if not combined:
        return {}
    return await _parse(_PERSON_PROMPT.format(text=combined[:8000]),
                        purpose="parse_person", model=model)


async def parse_job(
    raw_text: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Parse raw job posting text into structured fields."""
    if not raw_text or len(raw_text.strip()) < 10:
        return {}
    return await _parse(_JOB_PROMPT.format(text=raw_text[:4000]),
                        purpose="parse_job", model=model)


async def parse_company(
    raw_sections: dict[str, str],
    model: str | None = None,
) -> dict[str, Any]:
    """Parse raw company page sections into structured fields."""
    combined = "\n\n---\n\n".join(
        f"[{section.upper()}]\n{text}"
        for section, text in raw_sections.items()
        if text and len(text.strip()) > 10
    )
    if not combined:
        return {}
    return await _parse(_COMPANY_PROMPT.format(text=combined[:4000]),
                        purpose="parse_company", model=model)


async def _parse(prompt: str, purpose: str, model: str | None = None) -> dict[str, Any]:
    """Send prompt to LLM, record token usage, and parse the JSON response."""
    try:
        # --- Budget check: abort before spending if cap is hit ---
        _tracker.check_budget()

        llm, model_name = _get_llm(model)
        response = await llm.ainvoke(prompt)

        # Record token usage from response metadata
        usage = getattr(response, "usage_metadata", None) or {}
        input_tokens  = int(usage.get("input_tokens",  0))
        output_tokens = int(usage.get("output_tokens", 0))
        # Fallback: response_metadata from some LangChain versions
        if input_tokens == 0:
            rm = getattr(response, "response_metadata", {}) or {}
            tu = rm.get("token_usage") or rm.get("usage") or {}
            input_tokens  = int(tu.get("prompt_tokens",     tu.get("input_tokens",  0)))
            output_tokens = int(tu.get("completion_tokens", tu.get("output_tokens", 0)))

        _tracker.record(
            model=model_name,
            purpose=purpose,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

        text = response.content.strip()
        # Strip markdown code fences if present
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text)

    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed: %s", e)
        return {}
    except Exception as e:
        from pipeline.token_tracker import BudgetExceededError
        if isinstance(e, BudgetExceededError):
            logger.error("LLM budget cap hit — skipping parse: %s", e)
            raise  # re-raise so the caller knows parsing was skipped
        logger.warning("LLM parse failed: %s", e)
        return {}
