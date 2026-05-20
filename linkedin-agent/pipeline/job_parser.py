"""Enhanced job posting parser for extracting structured data from LinkedIn jobs.

This module parses raw LinkedIn job posting text into structured format with:
- Job details (title, company, location, type)
- Requirements and qualifications
- Responsibilities
- Benefits and compensation
- Application details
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


_JOB_PARSE_PROMPT = """You are an expert at parsing LinkedIn job postings. Extract structured information from this raw job posting text.

The text may contain:
- Job title and company information
- Location and work type (remote/hybrid/onsite)
- Job description and responsibilities
- Requirements and qualifications
- Benefits and compensation
- Application instructions
- UI elements and navigation text

Your task: Extract clean, structured job information.

Return ONLY valid JSON matching this schema:

{{
  "job": {{
    "title": "job title",
    "company": "company name",
    "location": "location string",
    "work_type": "remote | hybrid | onsite | null",
    "employment_type": "full-time | part-time | contract | internship | null",
    "experience_level": "entry | mid | senior | lead | executive | null",
    "posted_date": "relative date (e.g., '2d', '1w') or null",
    "applicants": "number of applicants or null",
    "salary_range": "salary range if mentioned or null",
    "easy_apply": true or false
  }},
  "description": {{
    "summary": "brief 2-3 sentence summary of the role",
    "responsibilities": [
      "key responsibility 1",
      "key responsibility 2"
    ],
    "requirements": {{
      "required": [
        "must-have skill/qualification 1",
        "must-have skill/qualification 2"
      ],
      "preferred": [
        "nice-to-have skill 1",
        "nice-to-have skill 2"
      ],
      "years_experience": "X+ years" or null,
      "education": "degree requirement or null"
    }},
    "tech_stack": [
      "technology 1",
      "technology 2"
    ],
    "benefits": [
      "benefit 1",
      "benefit 2"
    ]
  }},
  "company_info": {{
    "name": "company name",
    "industry": "industry or null",
    "size": "company size or null",
    "description": "brief company description or null",
    "followers": "follower count or null"
  }},
  "signals": {{
    "urgency_indicators": ["hiring urgently", "immediate start"],
    "growth_signals": ["expanding team", "new department"],
    "tech_signals": ["modern stack", "cutting-edge technology"],
    "culture_signals": ["remote-first", "flexible hours"],
    "keywords": ["main keywords from job posting"]
  }},
  "application": {{
    "url": "application URL or null",
    "contact_email": "contact email or null",
    "instructions": "special application instructions or null"
  }}
}}

IMPORTANT:
- Remove UI text like "Save", "Apply", "Show more"
- Extract clean content only
- Separate required vs preferred qualifications
- Identify all technologies mentioned
- Parse salary if mentioned (even if range)
- Extract company size/industry if available

Raw text:
{text}"""


async def parse_job(
    raw_text: str,
    model: str | None = None,
    preserve_raw: bool = True,
) -> Dict[str, Any]:
    """Parse raw LinkedIn job posting text into structured format.
    
    IMPORTANT: This function ALWAYS preserves the original raw data.
    Even if parsing fails, the raw text is returned in a fallback structure.
    
    Args:
        raw_text: Raw text from LinkedIn job scraping
        model: Optional OpenAI model override
        preserve_raw: If True, include raw text in output (default: True)
        
    Returns:
        Structured job data with all details
        If parsing fails, returns dict with raw data preserved
    """
    if not raw_text or len(raw_text.strip()) < 50:
        # Return raw data even if too short
        return {
            "_raw_text": raw_text,
            "_parse_status": "skipped_too_short",
            "job": {"title": "Unknown", "company": "Unknown"},
            "description": {"summary": raw_text[:200]},
            "signals": {}
        }
    
    try:
        _tracker.check_budget()
        
        llm, model_name = _get_llm(model)
        prompt = _JOB_PARSE_PROMPT.format(text=raw_text[:10000])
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
            purpose="parse_job",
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
        logger.warning("JSON parse failed for job: %s - PRESERVING RAW DATA", e)
        # Return raw data in fallback structure
        return {
            "_raw_text": raw_text,
            "_parse_status": "json_decode_error",
            "_error": str(e),
            "job": {"title": "Unknown", "company": "Unknown"},
            "description": {"summary": raw_text[:500]},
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
                "job": {"title": "Unknown", "company": "Unknown"},
                "description": {"summary": raw_text[:500]},
                "signals": {}
            }
        logger.warning("LLM job parse failed: %s - PRESERVING RAW DATA", e)
        return {
            "_raw_text": raw_text,
            "_parse_status": "parse_error",
            "_error": str(e),
            "job": {"title": "Unknown", "company": "Unknown"},
            "description": {"summary": raw_text[:500]},
            "signals": {}
        }


async def parse_jobs_batch(
    raw_jobs: List[str],
    model: str | None = None,
) -> List[Dict[str, Any]]:
    """Parse multiple job postings in batch.
    
    Args:
        raw_jobs: List of raw job posting texts
        model: Optional OpenAI model override
        
    Returns:
        List of parsed job data
    """
    results = []
    
    for i, raw_text in enumerate(raw_jobs):
        logger.info("Parsing job %d/%d", i + 1, len(raw_jobs))
        
        parsed = await parse_job(raw_text, model=model)
        if parsed:
            results.append(parsed)
    
    return results


def extract_tech_stack(text: str) -> List[str]:
    """Extract technology names from job description text.
    
    Uses pattern matching to identify common technologies.
    """
    tech_patterns = [
        # Languages
        r'\b(Python|JavaScript|TypeScript|Java|C\+\+|C#|Go|Rust|Ruby|PHP|Swift|Kotlin)\b',
        # Frameworks
        r'\b(React|Angular|Vue|Node\.js|Django|Flask|Spring|\.NET|Laravel|Rails)\b',
        # Databases
        r'\b(PostgreSQL|MySQL|MongoDB|Redis|Elasticsearch|DynamoDB|Cassandra)\b',
        # Cloud
        r'\b(AWS|Azure|GCP|Google Cloud|Kubernetes|Docker|Terraform)\b',
        # Tools
        r'\b(Git|Jenkins|CircleCI|Jira|Confluence|Slack)\b',
    ]
    
    tech_stack = set()
    for pattern in tech_patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        tech_stack.update(matches)
    
    return sorted(list(tech_stack))


def categorize_job_level(title: str, requirements: List[str]) -> str:
    """Categorize job seniority level based on title and requirements."""
    title_lower = title.lower()
    
    if any(word in title_lower for word in ['intern', 'trainee']):
        return 'internship'
    elif any(word in title_lower for word in ['junior', 'entry', 'associate']):
        return 'entry'
    elif any(word in title_lower for word in ['senior', 'sr.', 'lead']):
        return 'senior'
    elif any(word in title_lower for word in ['principal', 'staff', 'architect']):
        return 'lead'
    elif any(word in title_lower for word in ['director', 'vp', 'head', 'chief', 'cto', 'ceo']):
        return 'executive'
    
    # Check requirements for experience years
    for req in requirements:
        if '5+' in req or '5-' in req or 'five' in req.lower():
            return 'senior'
        elif '3+' in req or '3-' in req or 'three' in req.lower():
            return 'mid'
        elif '1+' in req or '1-' in req or 'one' in req.lower():
            return 'entry'
    
    return 'mid'  # Default


def extract_salary_range(text: str) -> Optional[str]:
    """Extract salary information from job text."""
    # Common salary patterns
    patterns = [
        r'\$[\d,]+\s*-\s*\$[\d,]+',  # $50,000 - $70,000
        r'[\d,]+\s*-\s*[\d,]+\s*(?:USD|BDT|EUR|GBP)',  # 50,000 - 70,000 USD
        r'(?:salary|compensation):\s*\$?[\d,]+',  # Salary: $50,000
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(0)
    
    return None
