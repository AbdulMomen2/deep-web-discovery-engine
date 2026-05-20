"""Enhanced post parser for extracting structured data from LinkedIn posts.

This module parses raw LinkedIn post text into structured format with:
- Post metadata (author, date, engagement)
- Post content (text, hashtags, mentions)
- Detected signals (pain points, buying signals, etc.)
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timedelta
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


_POST_PARSE_PROMPT = """You are an expert at parsing messy LinkedIn post data. Extract structured information from this raw text.

The text may contain:
- Multiple posts mixed together
- Navigation elements and UI text
- Engagement metrics (likes, comments, reposts)
- Author information
- Timestamps
- Hashtags and mentions

Your task: Extract EACH individual post and return as a JSON array.

Return ONLY valid JSON matching this schema:

[
  {{
    "author": {{
      "name": "full name or null",
      "headline": "title/headline or null",
      "profile_url": "LinkedIn profile URL or null",
      "connection_degree": "1st | 2nd | 3rd or null",
      "company": "current company or null"
    }},
    "post": {{
      "text": "main post content (clean, without UI elements)",
      "posted_date": "relative date (e.g., '2d', '1w', '3mo', '8mo') or null",
      "engagement": {{
        "likes": number or null,
        "comments": number or null,
        "reposts": number or null
      }},
      "hashtags": ["hashtag1", "hashtag2"],
      "mentions": ["@person1", "@person2"],
      "media_type": "text | image | video | document | poll or null",
      "post_url": "direct post URL or null",
      "is_repost": true or false
    }},
    "signals": {{
      "pain_points": ["specific pain point mentioned"],
      "buying_signals": ["indication of active evaluation/purchase intent"],
      "growth_signals": ["hiring, expansion, funding mentions"],
      "competitor_mentions": ["competitor names or products mentioned"],
      "topic_keywords": ["main topics discussed"],
      "call_to_action": ["any CTAs like 'register', 'join', 'apply']"
    }},
    "sentiment": "positive | neutral | negative | mixed",
    "post_type": "personal_update | thought_leadership | company_announcement | job_posting | question | poll | celebration | event_announcement | repost"
  }}
]

IMPORTANT:
- Split multiple posts into separate array items
- Remove UI text like "Like Comment Repost Send", "Show more", "Feed post number X"
- Extract clean post content only
- Parse engagement numbers (e.g., "30 reactions" → 30)
- Identify if it's a repost (look for "reposted this")
- Extract all hashtags (including those with # symbol)
- If no posts found, return empty array []

Raw text:
{text}"""


_SIGNAL_DETECTION_PROMPT = """You are a B2B sales signal detection engine. Analyze this LinkedIn post and identify structured intent signals.

For each signal type, extract specific evidence from the post:

SIGNAL TYPES:
1. PAIN_POINT_EXPRESSED - Explicit problems, challenges, frustrations
2. BUYING_SIGNAL - Active evaluation, asking for recommendations
3. GROWTH_SIGNAL - Hiring, expansion, new products, funding
4. COMPETITOR_ENGAGEMENT - Mentions of competitor products/services
5. AUTHORITY_SIGNAL - Decision-making authority indicators
6. TIMING_SIGNAL - Recent changes creating urgency
7. TOPIC_AFFINITY - Consistent engagement with relevant topics

Post data:
{post_data}

Campaign context:
{campaign_context}

Return a JSON array of detected signals:
[
  {{
    "signal_type": "PAIN_POINT_EXPRESSED | BUYING_SIGNAL | GROWTH_SIGNAL | etc.",
    "evidence": "verbatim quote or close paraphrase",
    "source_field": "post_text | post_engagement | author_headline",
    "date": "ISO date or null",
    "recency_estimate_days": integer or null,
    "confidence": "high | medium | low",
    "strength": "strong | moderate | weak",
    "notes": "additional context"
  }}
]

If no signals detected, return []. No preamble, only JSON array.
"""


async def parse_post(
    raw_text: str,
    model: str | None = None,
    preserve_raw: bool = True,
) -> List[Dict[str, Any]]:
    """Parse raw LinkedIn post text into structured format.
    
    IMPORTANT: This function ALWAYS preserves the original raw data.
    Even if parsing fails, the raw text is returned in a fallback structure.
    
    This function can handle:
    - Single posts
    - Multiple posts in one text block
    - Messy LinkedIn UI text mixed with content
    
    Args:
        raw_text: Raw text from LinkedIn post scraping
        model: Optional OpenAI model override
        preserve_raw: If True, include raw text in output (default: True)
        
    Returns:
        List of structured post data (one dict per post found)
        If parsing fails, returns list with single item containing raw data
    """
    if not raw_text or len(raw_text.strip()) < 10:
        # Return raw data even if too short
        return [{
            "_raw_text": raw_text,
            "_parse_status": "skipped_too_short",
            "author": {},
            "post": {"text": raw_text},
            "signals": {},
            "post_type": "unknown"
        }]
    
    try:
        _tracker.check_budget()
        
        llm, model_name = _get_llm(model)
        prompt = _POST_PARSE_PROMPT.format(text=raw_text[:12000])  # Increased limit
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
            purpose="parse_post",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        
        text = response.content.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        
        parsed = json.loads(text)
        
        # Ensure it's a list
        if isinstance(parsed, dict):
            parsed = [parsed]
        elif not isinstance(parsed, list):
            # Parsing returned unexpected format - preserve raw
            logger.warning("Unexpected parse format, preserving raw data")
            return [{
                "_raw_text": raw_text,
                "_parse_status": "unexpected_format",
                "_llm_response": text[:500],
                "author": {},
                "post": {"text": raw_text},
                "signals": {},
                "post_type": "unknown"
            }]
        
        # Add raw text and parse status to each parsed post
        for i, post_data in enumerate(parsed):
            if preserve_raw:
                post_data["_raw_text"] = raw_text
                post_data["_parse_status"] = "success"
                post_data["_parsed_at"] = datetime.utcnow().isoformat()
            
            # Calculate recency for each post
            if post_data.get("post", {}).get("posted_date"):
                post_data["recency_days"] = _parse_relative_date(
                    post_data["post"]["posted_date"]
                )
        
        return parsed
        
    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed for post: %s - PRESERVING RAW DATA", e)
        # Return raw data in fallback structure
        return [{
            "_raw_text": raw_text,
            "_parse_status": "json_decode_error",
            "_error": str(e),
            "author": {},
            "post": {"text": raw_text},
            "signals": {},
            "post_type": "unknown"
        }]
    except Exception as e:
        from pipeline.token_tracker import BudgetExceededError
        if isinstance(e, BudgetExceededError):
            logger.error("LLM budget cap hit — PRESERVING RAW DATA: %s", e)
            return [{
                "_raw_text": raw_text,
                "_parse_status": "budget_exceeded",
                "_error": str(e),
                "author": {},
                "post": {"text": raw_text},
                "signals": {},
                "post_type": "unknown"
            }]
        logger.warning("LLM post parse failed: %s - PRESERVING RAW DATA", e)
        return [{
            "_raw_text": raw_text,
            "_parse_status": "parse_error",
            "_error": str(e),
            "author": {},
            "post": {"text": raw_text},
            "signals": {},
            "post_type": "unknown"
        }]


async def detect_signals_from_post(
    post_data: Dict[str, Any],
    campaign_context: Dict[str, Any],
    model: str | None = None,
) -> List[Dict[str, Any]]:
    """Detect intent signals from a parsed post using AI.
    
    Args:
        post_data: Structured post data from parse_post()
        campaign_context: Campaign config with product, pain_angle, competitors
        model: Optional OpenAI model override
        
    Returns:
        List of detected signals with evidence and scoring metadata
    """
    if not post_data:
        return []
    
    try:
        _tracker.check_budget()
        
        llm, model_name = _get_llm(model)
        prompt = _SIGNAL_DETECTION_PROMPT.format(
            post_data=json.dumps(post_data, indent=2),
            campaign_context=json.dumps(campaign_context, indent=2)
        )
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
            purpose="detect_post_signals",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        
        text = response.content.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        
        signals = json.loads(text)
        return signals if isinstance(signals, list) else []
        
    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed for signal detection: %s", e)
        return []
    except Exception as e:
        from pipeline.token_tracker import BudgetExceededError
        if isinstance(e, BudgetExceededError):
            logger.error("LLM budget cap hit — skipping signal detection: %s", e)
            raise
        logger.warning("Signal detection failed: %s", e)
        return []


async def parse_posts_batch(
    raw_posts: List[str],
    campaign_context: Optional[Dict[str, Any]] = None,
    model: str | None = None,
) -> List[Dict[str, Any]]:
    """Parse multiple posts and detect signals in batch.
    
    Args:
        raw_posts: List of raw post texts
        campaign_context: Optional campaign config for signal detection
        model: Optional OpenAI model override
        
    Returns:
        List of parsed posts with detected signals (flattened from all inputs)
    """
    all_results = []
    
    for i, raw_text in enumerate(raw_posts):
        logger.info("Parsing post batch %d/%d", i + 1, len(raw_posts))
        
        # Parse posts (may return multiple posts from one text block)
        parsed_posts = await parse_post(raw_text, model=model)
        if not parsed_posts:
            continue
        
        # Detect signals for each parsed post if campaign context provided
        for parsed in parsed_posts:
            if campaign_context:
                signals = await detect_signals_from_post(
                    parsed, campaign_context, model=model
                )
                parsed["detected_signals"] = signals
            
            all_results.append(parsed)
    
    logger.info("Parsed %d total posts from %d input blocks", len(all_results), len(raw_posts))
    return all_results


def _parse_relative_date(relative_str: str) -> Optional[int]:
    """Convert LinkedIn relative date string to days ago.
    
    Examples:
        "2d" -> 2
        "1w" -> 7
        "3mo" -> 90
        "1y" -> 365
    """
    if not relative_str:
        return None
    
    relative_str = relative_str.strip().lower()
    
    # Extract number and unit
    match = re.match(r"(\d+)\s*(d|day|w|week|mo|month|y|year|h|hour|m|min)", relative_str)
    if not match:
        return None
    
    num = int(match.group(1))
    unit = match.group(2)
    
    # Convert to days
    if unit in ("d", "day"):
        return num
    elif unit in ("w", "week"):
        return num * 7
    elif unit in ("mo", "month"):
        return num * 30
    elif unit in ("y", "year"):
        return num * 365
    elif unit in ("h", "hour"):
        return max(1, num // 24)  # Round up to at least 1 day
    elif unit in ("m", "min"):
        return 1  # Treat as today
    
    return None


def extract_posts_from_profile_raw(raw_sections: Dict[str, str]) -> List[str]:
    """Extract individual posts from raw profile sections.
    
    LinkedIn profile scraping returns posts as a single text block.
    This function splits them into individual posts.
    
    Args:
        raw_sections: Raw sections dict from profile scraping
        
    Returns:
        List of individual post texts
    """
    posts_text = raw_sections.get("posts", "")
    if not posts_text:
        return []
    
    # Split on common post boundaries
    # LinkedIn posts typically have engagement buttons: Like, Comment, Repost, Send
    post_boundaries = re.split(
        r'\n(?=.*?(?:Like|Comment|Repost|Send)\n)',
        posts_text
    )
    
    # Filter out empty or too-short segments
    posts = [p.strip() for p in post_boundaries if len(p.strip()) > 50]
    
    logger.info("Extracted %d posts from profile raw data", len(posts))
    return posts
