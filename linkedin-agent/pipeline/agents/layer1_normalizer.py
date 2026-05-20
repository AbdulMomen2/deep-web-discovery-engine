"""Layer 1: Data Normalization & Signal Detection

This layer accepts raw scraped data from any source and:
1. Maps it to the universal entity schema
2. Detects raw intent signals with recency metadata

No AI is used in this layer - it's pure deterministic code.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Dict, List
from pipeline.state import LeadState, SignalRaw

logger = logging.getLogger(__name__)


# Signal type definitions
SIGNAL_TYPES = {
    # Person signals
    "changed_jobs": "Started a new role recently",
    "posted_pain_point": "Publicly posted about a business problem",
    "posted_about_topic": "Actively discussing a topic relevant to our product",
    "commented_on_competitor": "Engaged with a competitor's content",
    "liked_competitor_post": "Liked content from a competitor",
    "follows_competitor": "Follows a competitor company page",
    "follows_influencer": "Follows relevant industry influencers",
    "asked_for_recommendation": "Publicly asked for tool/service recommendation",
    "announced_initiative": "Announced a new project, product, or goal",
    "hiring_signal": "Their company is actively hiring",
    
    # Company signals
    "raised_funding": "Company announced a funding round",
    "rapid_headcount_growth": "Company grew headcount significantly",
    "new_product_launch": "Company launched a new product",
    "entered_new_market": "Company announced expansion",
    
    # Business listing signals (Google Maps)
    "no_website": "Business has no website",
    "no_domain": "Business has no owned domain",
    "low_rating": "Business has a low review rating",
    "high_reviews_low_rating": "High volume, low satisfaction — reputation risk",
    "new_listing": "Business listing is new",
    "no_hours_listed": "Business hasn't filled out basic profile info",
    "facebook_as_website": "Only has Facebook as web presence",
    
    # Job posting signals
    "posted_job_recently": "Company posted a relevant job within recency window",
    "multiple_open_roles": "Company has multiple open positions simultaneously",
    "hiring_for_role_type": "Specific role type indicates a known pain",
}


def normalizer_node(state: LeadState) -> LeadState:
    """Route to the correct normalizer based on source type."""
    source = state["source_type"]
    
    normalizers = {
        "linkedin_profile": normalize_linkedin_profile,
        "linkedin_post": normalize_linkedin_post,
        "linkedin_comment": normalize_linkedin_comment,
        "linkedin_company": normalize_linkedin_company,
        "linkedin_job": normalize_linkedin_job,
        "google_maps": normalize_google_maps,
        "custom": normalize_custom,
    }
    
    normalizer_fn = normalizers.get(source, normalize_custom)
    entity = normalizer_fn(state["raw_data"])
    
    state["entity"] = entity
    state["current_layer"] = 1
    
    return state


def signal_detector_node(state: LeadState) -> LeadState:
    """Scan normalized entity and emit raw signals with recency."""
    entity = state["entity"]
    signals: List[SignalRaw] = []
    
    # Detect signals based on entity type
    if entity["type"] == "person":
        signals.extend(_detect_person_signals(entity))
    elif entity["type"] == "business":
        signals.extend(_detect_business_signals(entity))
    
    state["signals_raw"] = signals
    logger.info("Detected %d raw signals", len(signals))
    
    return state


def normalize_linkedin_profile(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize LinkedIn profile data to universal entity schema."""
    structured = raw_data.get("structured", {})
    raw = raw_data.get("raw", {})
    
    # Extract person info
    person_data = {
        "headline": structured.get("headline", ""),
        "about": structured.get("about", ""),
        "current_role_title": structured.get("current_title", ""),
        "current_role_started": "",
        "tenure_months": 0,
        "previous_roles": [],
        "education": structured.get("education", []),
        "skills": structured.get("skills", []),
        "connections": _parse_number(structured.get("connections", "0")),
        "followers": 0,
    }
    
    # Parse experience for current role
    experience = structured.get("experience", [])
    if experience:
        current = experience[0]
        person_data["current_role_title"] = current.get("title", "")
        person_data["current_role_started"] = current.get("duration", "")
        person_data["previous_roles"] = experience[1:] if len(experience) > 1 else []
    
    # Extract activity data
    activity_data = {
        "posts_last_30d": [],
        "comments_last_30d": [],
        "liked_posts": [],
        "followed_companies": [],
        "followed_people": [],
        "groups": [],
    }
    
    # Parse posts if available
    if "posts" in raw_data:
        posts_raw = raw_data.get("posts", [])
        if isinstance(posts_raw, list):
            activity_data["posts_last_30d"] = posts_raw
    
    entity = {
        "name": structured.get("name", ""),
        "type": "person",
        "category": person_data["current_role_title"],
        "industry": "",
        "location": {
            "city": "",
            "region": "",
            "country": "",
            "raw_address": structured.get("location", ""),
            "coordinates": {"lat": 0.0, "lng": 0.0}
        },
        "contact": {
            "phone": structured.get("phone", ""),
            "email": structured.get("email", ""),
            "website": "",
            "linkedin_url": raw_data.get("url", ""),
            "domain": ""
        },
        "company": {
            "name": structured.get("current_company", ""),
            "size": "",
            "funding_stage": "",
            "last_funding_date": "",
            "last_funding_amount": "",
            "is_hiring": False,
            "open_roles": [],
            "tech_stack": [],
            "linkedin_url": "",
            "domain": ""
        },
        "person": person_data,
        "activity": activity_data,
        "reputation": {
            "reviews_count": 0,
            "reviews_average": 0.0,
            "rating_category": ""
        },
        "meta": {
            "source_type": "linkedin_profile",
            "source_url": raw_data.get("url", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "run_id": ""
        }
    }
    
    # Parse location
    location_str = structured.get("location", "")
    if location_str:
        parts = [p.strip() for p in location_str.split(",")]
        if len(parts) >= 2:
            entity["location"]["city"] = parts[0]
            entity["location"]["country"] = parts[-1]
            if len(parts) >= 3:
                entity["location"]["region"] = parts[1]
    
    return entity


def normalize_linkedin_post(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize LinkedIn post data to universal entity schema."""
    # Post data is typically embedded in profile data
    # This normalizer handles standalone post objects
    
    post = raw_data.get("post", {})
    author = raw_data.get("author", {})
    
    entity = {
        "name": author.get("name", ""),
        "type": "person",
        "category": author.get("headline", ""),
        "industry": "",
        "location": {"city": "", "region": "", "country": "", "raw_address": "", "coordinates": {"lat": 0.0, "lng": 0.0}},
        "contact": {
            "phone": "",
            "email": "",
            "website": "",
            "linkedin_url": author.get("profile_url", ""),
            "domain": ""
        },
        "company": {
            "name": "", "size": "", "funding_stage": "", "last_funding_date": "",
            "last_funding_amount": "", "is_hiring": False, "open_roles": [],
            "tech_stack": [], "linkedin_url": "", "domain": ""
        },
        "person": {
            "headline": author.get("headline", ""),
            "about": "",
            "current_role_title": author.get("headline", ""),
            "current_role_started": "",
            "tenure_months": 0,
            "previous_roles": [],
            "education": [],
            "skills": [],
            "connections": 0,
            "followers": 0,
        },
        "activity": {
            "posts_last_30d": [post],
            "comments_last_30d": [],
            "liked_posts": [],
            "followed_companies": [],
            "followed_people": [],
            "groups": [],
        },
        "reputation": {"reviews_count": 0, "reviews_average": 0.0, "rating_category": ""},
        "meta": {
            "source_type": "linkedin_post",
            "source_url": post.get("post_url", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "run_id": ""
        }
    }
    
    return entity


def normalize_linkedin_comment(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize LinkedIn comment data."""
    # Similar to post normalization
    return normalize_linkedin_post(raw_data)


def normalize_linkedin_company(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize LinkedIn company data to universal entity schema."""
    structured = raw_data.get("structured", {})
    
    entity = {
        "name": structured.get("name", ""),
        "type": "business",
        "category": structured.get("industry", ""),
        "industry": structured.get("industry", ""),
        "location": {
            "city": "",
            "region": "",
            "country": "",
            "raw_address": structured.get("headquarters", ""),
            "coordinates": {"lat": 0.0, "lng": 0.0}
        },
        "contact": {
            "phone": "",
            "email": "",
            "website": structured.get("website", ""),
            "linkedin_url": raw_data.get("url", ""),
            "domain": _extract_domain(structured.get("website", ""))
        },
        "company": {
            "name": structured.get("name", ""),
            "size": structured.get("size", ""),
            "funding_stage": "",
            "last_funding_date": "",
            "last_funding_amount": "",
            "is_hiring": False,
            "open_roles": [],
            "tech_stack": [],
            "linkedin_url": raw_data.get("url", ""),
            "domain": _extract_domain(structured.get("website", ""))
        },
        "person": {
            "headline": "", "about": "", "current_role_title": "",
            "current_role_started": "", "tenure_months": 0, "previous_roles": [],
            "education": [], "skills": [], "connections": 0, "followers": 0,
        },
        "activity": {
            "posts_last_30d": [],
            "comments_last_30d": [],
            "liked_posts": [],
            "followed_companies": [],
            "followed_people": [],
            "groups": [],
        },
        "reputation": {"reviews_count": 0, "reviews_average": 0.0, "rating_category": ""},
        "meta": {
            "source_type": "linkedin_company",
            "source_url": raw_data.get("url", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "run_id": ""
        }
    }
    
    return entity


def normalize_linkedin_job(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize LinkedIn job posting data."""
    structured = raw_data.get("structured", {})
    
    entity = {
        "name": structured.get("company", ""),
        "type": "business",
        "category": structured.get("industry", ""),
        "industry": "",
        "location": {
            "city": "",
            "region": "",
            "country": "",
            "raw_address": structured.get("location", ""),
            "coordinates": {"lat": 0.0, "lng": 0.0}
        },
        "contact": {
            "phone": "", "email": "", "website": "",
            "linkedin_url": "", "domain": ""
        },
        "company": {
            "name": structured.get("company", ""),
            "size": "",
            "funding_stage": "",
            "last_funding_date": "",
            "last_funding_amount": "",
            "is_hiring": True,
            "open_roles": [structured.get("title", "")],
            "tech_stack": [],
            "linkedin_url": "",
            "domain": ""
        },
        "person": {
            "headline": "", "about": "", "current_role_title": "",
            "current_role_started": "", "tenure_months": 0, "previous_roles": [],
            "education": [], "skills": [], "connections": 0, "followers": 0,
        },
        "activity": {
            "posts_last_30d": [],
            "comments_last_30d": [],
            "liked_posts": [],
            "followed_companies": [],
            "followed_people": [],
            "groups": [],
        },
        "reputation": {"reviews_count": 0, "reviews_average": 0.0, "rating_category": ""},
        "meta": {
            "source_type": "linkedin_job",
            "source_url": raw_data.get("url", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "run_id": ""
        }
    }
    
    return entity


def normalize_google_maps(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize Google Maps business listing data."""
    # Placeholder for Google Maps integration
    return {
        "name": raw_data.get("name", ""),
        "type": "business",
        "category": raw_data.get("category", ""),
        "industry": raw_data.get("category", ""),
        "location": {
            "city": raw_data.get("city", ""),
            "region": raw_data.get("region", ""),
            "country": raw_data.get("country", ""),
            "raw_address": raw_data.get("address", ""),
            "coordinates": raw_data.get("coordinates", {"lat": 0.0, "lng": 0.0})
        },
        "contact": {
            "phone": raw_data.get("phone", ""),
            "email": "",
            "website": raw_data.get("website", ""),
            "linkedin_url": "",
            "domain": _extract_domain(raw_data.get("website", ""))
        },
        "company": {
            "name": raw_data.get("name", ""),
            "size": "",
            "funding_stage": "",
            "last_funding_date": "",
            "last_funding_amount": "",
            "is_hiring": False,
            "open_roles": [],
            "tech_stack": [],
            "linkedin_url": "",
            "domain": _extract_domain(raw_data.get("website", ""))
        },
        "person": {
            "headline": "", "about": "", "current_role_title": "",
            "current_role_started": "", "tenure_months": 0, "previous_roles": [],
            "education": [], "skills": [], "connections": 0, "followers": 0,
        },
        "activity": {
            "posts_last_30d": [],
            "comments_last_30d": [],
            "liked_posts": [],
            "followed_companies": [],
            "followed_people": [],
            "groups": [],
        },
        "reputation": {
            "reviews_count": raw_data.get("reviews_count", 0),
            "reviews_average": raw_data.get("rating", 0.0),
            "rating_category": _categorize_rating(raw_data.get("rating", 0.0))
        },
        "meta": {
            "source_type": "google_maps",
            "source_url": raw_data.get("url", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "run_id": ""
        }
    }


def normalize_custom(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize custom data format."""
    # Flexible normalizer for custom data sources
    return raw_data.get("entity", {})


def _detect_person_signals(entity: Dict[str, Any]) -> List[SignalRaw]:
    """Detect signals from person entity."""
    signals: List[SignalRaw] = []
    person = entity.get("person", {})
    activity = entity.get("activity", {})
    company = entity.get("company", {})
    
    # Check for job change
    if person.get("tenure_months", 0) <= 3:
        signals.append({
            "type": "changed_jobs",
            "value": f"Started {person.get('current_role_title', 'new role')} recently",
            "source": "person.tenure_months",
            "detected_at": datetime.utcnow().isoformat(),
            "recency_days": person.get("tenure_months", 0) * 30
        })
    
    # Check posts for pain points
    posts = activity.get("posts_last_30d", [])
    for post in posts:
        if isinstance(post, dict):
            # Check for pain point keywords
            text = post.get("text", "")
            if _contains_pain_keywords(text):
                recency = post.get("recency_days", 30)
                signals.append({
                    "type": "posted_pain_point",
                    "value": text[:200],
                    "source": "activity.posts",
                    "detected_at": datetime.utcnow().isoformat(),
                    "recency_days": recency
                })
    
    # Check for hiring signals
    if company.get("is_hiring"):
        signals.append({
            "type": "hiring_signal",
            "value": f"Company hiring for {len(company.get('open_roles', []))} roles",
            "source": "company.is_hiring",
            "detected_at": datetime.utcnow().isoformat(),
            "recency_days": 7  # Assume recent
        })
    
    return signals


def _detect_business_signals(entity: Dict[str, Any]) -> List[SignalRaw]:
    """Detect signals from business entity."""
    signals: List[SignalRaw] = []
    company = entity.get("company", {})
    contact = entity.get("contact", {})
    reputation = entity.get("reputation", {})
    
    # Check for no website
    if not contact.get("website") or not contact.get("domain"):
        signals.append({
            "type": "no_website",
            "value": "Business has no website",
            "source": "contact.website",
            "detected_at": datetime.utcnow().isoformat(),
            "recency_days": 0  # Permanent state
        })
    
    # Check for Facebook as website
    website = contact.get("website", "")
    if "facebook.com" in website.lower():
        signals.append({
            "type": "facebook_as_website",
            "value": "Only has Facebook as web presence",
            "source": "contact.website",
            "detected_at": datetime.utcnow().isoformat(),
            "recency_days": 0
        })
    
    # Check for low rating
    if reputation.get("reviews_count", 0) > 10:
        rating = reputation.get("reviews_average", 0.0)
        if rating < 3.5:
            signals.append({
                "type": "low_rating",
                "value": f"Rating: {rating}/5.0",
                "source": "reputation.reviews_average",
                "detected_at": datetime.utcnow().isoformat(),
                "recency_days": 0
            })
    
    # Check for hiring
    if company.get("is_hiring"):
        signals.append({
            "type": "posted_job_recently",
            "value": f"Hiring for {len(company.get('open_roles', []))} positions",
            "source": "company.open_roles",
            "detected_at": datetime.utcnow().isoformat(),
            "recency_days": 7
        })
    
    return signals


def _contains_pain_keywords(text: str) -> bool:
    """Check if text contains pain point keywords."""
    pain_keywords = [
        "struggling", "challenge", "problem", "issue", "difficult",
        "frustrated", "can't find", "wish there was", "looking for",
        "need help", "anyone know", "recommend", "suggestion"
    ]
    text_lower = text.lower()
    return any(keyword in text_lower for keyword in pain_keywords)


def _parse_number(value: str) -> int:
    """Parse number from string like '500+' or '1,234'."""
    if not value:
        return 0
    # Remove non-numeric characters except digits
    numeric = re.sub(r'[^\d]', '', str(value))
    return int(numeric) if numeric else 0


def _extract_domain(url: str) -> str:
    """Extract domain from URL."""
    if not url:
        return ""
    match = re.search(r'https?://(?:www\.)?([^/]+)', url)
    return match.group(1) if match else ""


def _categorize_rating(rating: float) -> str:
    """Categorize rating into excellent/good/average/poor."""
    if rating >= 4.5:
        return "excellent"
    elif rating >= 4.0:
        return "good"
    elif rating >= 3.0:
        return "average"
    else:
        return "poor"
