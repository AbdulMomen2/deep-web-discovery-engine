"""Comprehensive LinkedIn profile parser - captures EVERYTHING.

This parser extracts ALL data from a LinkedIn profile including:
- Basic info (name, headline, location)
- About section
- Experience and education
- Skills and endorsements
- Activity (posts, comments, images)
- Connections and followers
- Sidebar suggestions (people you may know)
- Groups and interests
- Companies followed
- Honors and awards
- Publications
- Volunteering
- Recommendations
- And EVERYTHING else on the page

IMPORTANT: This parser NEVER loses data. All raw text is preserved.
"""

from __future__ import annotations

import json
import logging
import os
import re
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


_PROFILE_PARSE_PROMPT = """You are an expert at parsing complete LinkedIn profiles. Extract ALL information from this profile page.

IMPORTANT: Extract EVERYTHING - do not skip any section, no matter how small.

The profile may contain:
- Basic info (name, headline, location, connections)
- About section
- Open to work status
- Experience history
- Education
- Skills
- Activity (posts, comments, images)
- Honors & awards
- Publications
- Volunteering
- Interests (companies, groups, newsletters, schools)
- Sidebar suggestions (people you may know, more profiles for you)
- Mutual connections
- Contact info
- And ANY other sections

Return ONLY valid JSON matching this comprehensive schema:

{{
  "basic_info": {{
    "name": "full name",
    "headline": "professional headline",
    "location": "location string",
    "connection_degree": "1st | 2nd | 3rd or null",
    "connections": "connection count (e.g., '500+')",
    "followers": "follower count or null",
    "mutual_connections": ["list of mutual connection names"],
    "profile_url": "LinkedIn profile URL or null"
  }},
  "open_to_work": {{
    "is_open": true or false,
    "locations": ["location 1", "location 2"],
    "work_types": ["On-site", "Hybrid", "Remote"],
    "details": "any additional details or null"
  }},
  "about": {{
    "text": "complete about section text",
    "key_points": ["extracted key point 1", "key point 2"]
  }},
  "experience": [
    {{
      "title": "job title",
      "company": "company name",
      "employment_type": "Full-time | Part-time | Contract | Freelance | Internship",
      "duration": "duration string",
      "location": "location or null",
      "description": "job description or null",
      "skills": ["skill 1", "skill 2"]
    }}
  ],
  "education": [
    {{
      "school": "school name",
      "degree": "degree name or null",
      "field_of_study": "field or null",
      "duration": "duration string or null",
      "description": "description or null",
      "activities": "activities or null",
      "skills": ["skill 1", "skill 2"]
    }}
  ],
  "skills": [
    {{
      "name": "skill name",
      "endorsements": "endorsement count or null"
    }}
  ],
  "activity": {{
    "followers": "follower count or null",
    "posts": [
      {{
        "text": "post content",
        "posted_date": "relative date",
        "engagement": {{
          "reactions": number or null,
          "comments": number or null,
          "reposts": number or null
        }},
        "media_count": number or null
      }}
    ],
    "comments": ["comment text 1", "comment text 2"],
    "images": ["image description 1", "image description 2"]
  }},
  "volunteering": [
    {{
      "role": "volunteer role",
      "organization": "organization name",
      "duration": "duration or null",
      "cause": "cause area or null",
      "description": "description or null"
    }}
  ],
  "publications": [
    {{
      "title": "publication title",
      "publisher": "publisher name",
      "date": "publication date",
      "description": "description or null",
      "url": "publication URL or null"
    }}
  ],
  "honors_awards": [
    {{
      "title": "award title",
      "issuer": "issuing organization",
      "date": "date issued",
      "description": "description or null",
      "associated_with": "associated organization or null"
    }}
  ],
  "interests": {{
    "companies": [
      {{
        "name": "company name",
        "followers": "follower count or null",
        "following": true or false
      }}
    ],
    "groups": [
      {{
        "name": "group name",
        "members": "member count or null"
      }}
    ],
    "newsletters": ["newsletter 1", "newsletter 2"],
    "schools": ["school 1", "school 2"]
  }},
  "sidebar_suggestions": {{
    "people_you_may_know": [
      {{
        "name": "person name",
        "headline": "headline",
        "connection_degree": "2nd | 3rd",
        "mutual_connections": "mutual connection info or null"
      }}
    ],
    "more_profiles_for_you": [
      {{
        "name": "person name",
        "headline": "headline",
        "connection_degree": "2nd | 3rd"
      }}
    ],
    "explore_premium_profiles": [
      {{
        "name": "person name",
        "headline": "headline"
      }}
    ]
  }},
  "pages_for_you": [
    {{
      "name": "page/company name",
      "type": "company | group | newsletter",
      "followers": "follower count or null",
      "mutual_connections_following": "X connections follow this page"
    }}
  ],
  "contact_info": {{
    "email": "email or null",
    "phone": "phone or null",
    "website": "website URL or null",
    "linkedin_url": "LinkedIn URL",
    "twitter": "Twitter handle or null",
    "other": ["any other contact info"]
  }},
  "additional_sections": {{
    "certifications": ["cert 1", "cert 2"],
    "languages": ["language 1", "language 2"],
    "projects": ["project 1", "project 2"],
    "courses": ["course 1", "course 2"],
    "test_scores": ["score 1", "score 2"],
    "organizations": ["org 1", "org 2"],
    "other": ["any other sections found"]
  }},
  "metadata": {{
    "profile_completeness": "estimate of profile completeness",
    "last_active": "last activity indicator or null",
    "premium_status": "premium | basic | null",
    "open_link": true or false,
    "creator_mode": true or false
  }}
}}

CRITICAL RULES:
1. Extract EVERYTHING - no section is too small
2. Preserve exact text from all sections
3. Include all sidebar suggestions and recommendations
4. Capture all mutual connections mentioned
5. Extract all companies, groups, newsletters followed
6. Include all posts, comments, and activity
7. Get all honors, awards, publications
8. Capture volunteering and causes
9. Extract contact info if visible
10. Include "Pages for you" and "You might like" sections
11. Get "People you may know" and "More profiles for you"
12. If a section exists but is empty, include it as empty array/object
13. Never skip or summarize - extract complete text

Raw profile text:
{text}"""


async def parse_profile(
    raw_text: str,
    model: str | None = None,
    preserve_raw: bool = True,
) -> Dict[str, Any]:
    """Parse complete LinkedIn profile into comprehensive structured format.
    
    IMPORTANT: This function captures EVERYTHING from the profile.
    Even if parsing fails, ALL raw text is preserved.
    
    Args:
        raw_text: Complete raw text from LinkedIn profile page
        model: Optional OpenAI model override
        preserve_raw: If True, include raw text in output (default: True)
        
    Returns:
        Comprehensive structured profile data
        If parsing fails, returns dict with raw data preserved
    """
    if not raw_text or len(raw_text.strip()) < 100:
        # Return raw data even if too short
        return {
            "_raw_text": raw_text,
            "_parse_status": "skipped_too_short",
            "basic_info": {"name": "Unknown"},
            "about": {"text": raw_text[:500]},
        }
    
    try:
        _tracker.check_budget()
        
        llm, model_name = _get_llm(model)
        # Use larger context for comprehensive profiles
        prompt = _PROFILE_PARSE_PROMPT.format(text=raw_text[:15000])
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
            purpose="parse_profile",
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
            parsed["_raw_text_length"] = len(raw_text)
            parsed["_parse_status"] = "success"
            parsed["_parsed_at"] = datetime.utcnow().isoformat()
        
        # Add extraction statistics
        parsed["_extraction_stats"] = {
            "experience_count": len(parsed.get("experience", [])),
            "education_count": len(parsed.get("education", [])),
            "skills_count": len(parsed.get("skills", [])),
            "posts_count": len(parsed.get("activity", {}).get("posts", [])),
            "publications_count": len(parsed.get("publications", [])),
            "honors_count": len(parsed.get("honors_awards", [])),
            "volunteering_count": len(parsed.get("volunteering", [])),
            "sidebar_suggestions_count": len(parsed.get("sidebar_suggestions", {}).get("people_you_may_know", [])),
            "interests_companies_count": len(parsed.get("interests", {}).get("companies", [])),
            "interests_groups_count": len(parsed.get("interests", {}).get("groups", [])),
        }
        
        return parsed
        
    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed for profile: %s - PRESERVING RAW DATA", e)
        # Return raw data in fallback structure
        return {
            "_raw_text": raw_text,
            "_raw_text_length": len(raw_text),
            "_parse_status": "json_decode_error",
            "_error": str(e),
            "basic_info": {"name": "Unknown"},
            "about": {"text": raw_text[:1000]},
        }
    except Exception as e:
        from pipeline.token_tracker import BudgetExceededError
        if isinstance(e, BudgetExceededError):
            logger.error("LLM budget cap hit — PRESERVING RAW DATA: %s", e)
            return {
                "_raw_text": raw_text,
                "_raw_text_length": len(raw_text),
                "_parse_status": "budget_exceeded",
                "_error": str(e),
                "basic_info": {"name": "Unknown"},
                "about": {"text": raw_text[:1000]},
            }
        logger.warning("LLM profile parse failed: %s - PRESERVING RAW DATA", e)
        return {
            "_raw_text": raw_text,
            "_raw_text_length": len(raw_text),
            "_parse_status": "parse_error",
            "_error": str(e),
            "basic_info": {"name": "Unknown"},
            "about": {"text": raw_text[:1000]},
        }


async def parse_profiles_batch(
    raw_profiles: List[str],
    model: str | None = None,
) -> List[Dict[str, Any]]:
    """Parse multiple profiles in batch.
    
    Args:
        raw_profiles: List of raw profile texts
        model: Optional OpenAI model override
        
    Returns:
        List of parsed profile data (ALL raw data preserved)
    """
    results = []
    
    for i, raw_text in enumerate(raw_profiles):
        logger.info("Parsing profile %d/%d", i + 1, len(raw_profiles))
        
        parsed = await parse_profile(raw_text, model=model)
        results.append(parsed)
    
    return results


def extract_sections_from_raw(raw_text: str) -> Dict[str, str]:
    """Extract major sections from raw profile text using pattern matching.
    
    This is a fallback method that doesn't use AI - it just splits
    the text into sections based on common LinkedIn section headers.
    
    Returns dict with section names as keys and text as values.
    """
    sections = {}
    
    # Common LinkedIn section headers
    section_patterns = [
        r"^About$",
        r"^Activity$",
        r"^Experience$",
        r"^Education$",
        r"^Skills$",
        r"^Volunteering$",
        r"^Publications$",
        r"^Honors & awards$",
        r"^Interests$",
        r"^People you may know$",
        r"^More profiles for you$",
        r"^Explore Premium profiles$",
        r"^Pages for you$",
        r"^You might like$",
    ]
    
    lines = raw_text.split("\n")
    current_section = "header"
    current_text = []
    
    for line in lines:
        line_stripped = line.strip()
        
        # Check if this line is a section header
        is_section_header = False
        for pattern in section_patterns:
            if re.match(pattern, line_stripped, re.IGNORECASE):
                # Save previous section
                if current_text:
                    sections[current_section] = "\n".join(current_text)
                
                # Start new section
                current_section = line_stripped.lower().replace(" ", "_")
                current_text = []
                is_section_header = True
                break
        
        if not is_section_header:
            current_text.append(line)
    
    # Save last section
    if current_text:
        sections[current_section] = "\n".join(current_text)
    
    return sections
