"""Enhanced company profile parser for extracting structured data from LinkedIn companies.

This module parses raw LinkedIn company page text into structured format with:
- Company details (name, industry, size, location)
- About and description
- Specialties and focus areas
- Recent activity and posts
- Job openings
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from pipeline.token_tracker import tracker as _tracker

logger = logging.getLogger(__name__)

# Lazy LLM cache
_llm_cache: dict[str, Any] = {}


def _get_llm(model: str | None = None):
    from langchain_openai import ChatOpenAI
    m = model or os.environ.get("OPENAI_PARSE_MODEL", "gpt-4o-mini")
    if m not in _llm_cache:
        _llm_cache[m] = ChatOpenAI(model=m, temperature=0)
    return _llm_cache[m], m


_COMPANY_PARSE_PROMPT = """You are an expert at parsing LinkedIn company profiles. Extract structured information from this raw company page text.

The text may contain:
- Company name and basic info
- Industry and company size
- Location and headquarters
- About/description section
- Specialties and focus areas
- Recent posts and updates
- Job openings
- UI elements and navigation

Your task: Extract clean, structured company information.

Return ONLY valid JSON matching this schema:

{{
  "company": {{
    "name": "company name",
    "tagline": "company tagline or null",
    "industry": "primary industry",
    "size": "employee count range (e.g., '10,001+ employees')",
    "headquarters": "location string",
    "founded": "year founded or null",
    "website": "company website URL",
    "linkedin_url": "LinkedIn company page URL",
    "followers": "follower count or null",
    "employees_on_linkedin": "number of employees on LinkedIn or null"
  }},
  "about": {{
    "description": "main company description (2-3 paragraphs)",
    "mission": "mission statement if mentioned or null",
    "specialties": [
      "specialty 1",
      "specialty 2"
    ],
    "focus_areas": [
      "focus area 1",
      "focus area 2"
    ]
  }},
  "activity": {{
    "recent_posts_count": number or null,
    "posting_frequency": "active | moderate | low | null",
    "engagement_level": "high | medium | low | null",
    "topics": [
      "main topic 1",
      "main topic 2"
    ]
  }},
  "hiring": {{
    "is_hiring": true or false,
    "open_positions_count": number or null,
    "departments_hiring": [
      "department 1",
      "department 2"
    ],
    "recent_job_posts": [
      "job title 1",
      "job title 2"
    ]
  }},
  "signals": {{
    "growth_indicators": ["expanding", "new office", "funding"],
    "tech_focus": ["AI", "Cloud", "Mobile"],
    "culture_signals": ["remote-first", "diversity", "innovation"],
    "market_position": ["leader", "startup", "enterprise"],
    "keywords": ["main keywords from company profile"]
  }},
  "locations": [
    {{
      "type": "headquarters | office | branch",
      "city": "city name",
      "country": "country name"
    }}
  ]
}}

IMPORTANT:
- Remove UI text and navigation elements
- Extract clean content only
- Identify all specialties mentioned
- Parse employee count and follower numbers
- Detect hiring signals
- Extract all locations if multiple mentioned

Raw text:
{text}"""


async def parse_company(
    raw_text: str,
    model: str | None = None,
    preserve_raw: bool = True,
) -> Dict[str, Any]:
    """Parse raw LinkedIn company profile text into structured format.
    
    IMPORTANT: This function ALWAYS preserves the original raw data.
    Even if parsing fails, the raw text is returned in a fallback structure.
    
    Args:
        raw_text: Raw text from LinkedIn company scraping
        model: Optional OpenAI model override
        preserve_raw: If True, include raw text in output (default: True)
        
    Returns:
        Structured company data with all details
        If parsing fails, returns dict with raw data preserved
    """
    if not raw_text or len(raw_text.strip()) < 50:
        # Return raw data even if too short
        return {
            "_raw_text": raw_text,
            "_parse_status": "skipped_too_short",
            "company": {"name": "Unknown"},
            "about": {"description": raw_text[:200]},
            "signals": {}
        }
    
    try:
        _tracker.check_budget()
        
        llm, model_name = _get_llm(model)
        prompt = _COMPANY_PARSE_PROMPT.format(text=raw_text[:10000])
        response = await llm.ainvoke(prompt)
        
        # Record token usage
        usage = getattr(response, "usage_metadata", None) or {}
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        
        if input_tokens == 0:
            rm = getattr(response, "response_metadata", {}) or {}
            tu = rm.get("token_usage") or rm.get("usage") or {}
            input_tokens = int(tu.get("prompt_tokens", tu.get("input_tokens", 0)))
            output_tokens = int(tu.get("completion_tokens", tu.get("output_tokens", 0)))
        
        _tracker.record(
            model=model_name,
            purpose="parse_company",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        
        text = response.content.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        
        parsed = json.loads(text)
        
        # Add raw text and parse status
        if preserve_raw:
            parsed["_raw_text"] = raw_text
            parsed["_parse_status"] = "success"
            parsed["_parsed_at"] = datetime.utcnow().isoformat()
        
        return parsed
        
    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed for company: %s - PRESERVING RAW DATA", e)
        # Return raw data in fallback structure
        return {
            "_raw_text": raw_text,
            "_parse_status": "json_decode_error",
            "_error": str(e),
            "company": {"name": "Unknown"},
            "about": {"description": raw_text[:500]},
            "signals": {}
        }
    except Exception as e:
        from pipeline.token_tracker import BudgetExceededError
        if isinstance(e, BudgetExceededError):
            logger.error("LLM budget cap hit — PRESERVING RAW DATA: %s", e)
            return {
                "_raw_text": raw_text,
                "_parse_status": "budget_exceeded",
                "_error": str(e),
                "company": {"name": "Unknown"},
                "about": {"description": raw_text[:500]},
                "signals": {}
            }
        logger.warning("LLM company parse failed: %s - PRESERVING RAW DATA", e)
        return {
            "_raw_text": raw_text,
            "_parse_status": "parse_error",
            "_error": str(e),
            "company": {"name": "Unknown"},
            "about": {"description": raw_text[:500]},
            "signals": {}
        }


async def parse_companies_batch(
    raw_companies: List[str],
    model: str | None = None,
) -> List[Dict[str, Any]]:
    """Parse multiple company profiles in batch.
    
    Args:
        raw_companies: List of raw company profile texts
        model: Optional OpenAI model override
        
    Returns:
        List of parsed company data
    """
    results = []
    
    for i, raw_text in enumerate(raw_companies):
        logger.info("Parsing company %d/%d", i + 1, len(raw_companies))
        
        parsed = await parse_company(raw_text, model=model)
        if parsed:
            results.append(parsed)
    
    return results
