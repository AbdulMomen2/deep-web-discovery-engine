"""Master state object for the lead intelligence pipeline.

This module defines the complete state structure that flows through all 5 layers
of the multi-agent system. Each layer enriches the state with its outputs.
"""

from typing import TypedDict, Optional, List, Dict, Any


class SignalRaw(TypedDict):
    """Raw signal detected from scraped data."""
    type: str           # "changed_jobs" | "posted_pain" | "funding" | "hiring" | etc.
    value: str          # human-readable value
    source: str         # where in the raw data this was found
    detected_at: str    # ISO timestamp of when signal was detected
    recency_days: int   # how many days ago the signal event occurred


class SignalScored(TypedDict):
    """Signal with scoring applied."""
    type: str
    value: str
    base_weight: float
    recency_multiplier: float
    final_score: float
    strength: str       # "strong" | "moderate" | "weak"


class LeadState(TypedDict):
    """Complete state object that flows through all 5 layers."""
    
    # ── Input ──────────────────────────────────────────────────────────────
    raw_data: Dict[str, Any]
    source_type: str            # "linkedin_profile" | "linkedin_post" |
                                # "linkedin_company" | "linkedin_job" |
                                # "google_maps" | "custom"
    campaign_config: Dict[str, Any]
    run_id: str

    # ── Layer 1 Output ─────────────────────────────────────────────────────
    entity: Dict[str, Any]      # normalized entity record
    signals_raw: List[SignalRaw]

    # ── Layer 2 Output ─────────────────────────────────────────────────────
    signals_scored: List[SignalScored]
    icp_match: bool
    icp_fail_reason: Optional[str]
    raw_intent_score: float     # sum of all scored signal weights

    # ── Layer 3 Output ─────────────────────────────────────────────────────
    intent_score: int           # 0–100, AI-calibrated
    intent_tier: str            # "T1" | "T2" | "T3" | "dropped"
    intent_reasoning: str       # 2–4 sentence plain-English justification
    strongest_signal: Dict[str, Any]
    recommended_angle: str      # one-sentence hook direction

    # ── Layer 4 Output ─────────────────────────────────────────────────────
    psychological_profile: Dict[str, Any]
    communication_style: str    # "formal" | "casual" | "technical" | "storytelling"
    ego_anchor: str             # what identity they perform publicly
    current_obsession: str      # dominant topic last 30 days
    skepticism_level: str       # "low" | "medium" | "high"
    trigger_event: Dict[str, Any]

    # ── Layer 5 Output ─────────────────────────────────────────────────────
    outreach_dm1: str
    outreach_dm2: str
    outreach_dm3: str
    outreach_email_subject: str
    outreach_email_body: str
    outreach_channel: str       # "linkedin" | "email" | "whatsapp" | "phone"

    # ── Control Flow ───────────────────────────────────────────────────────
    should_drop: bool
    drop_reason: Optional[str]
    errors: List[str]
    current_layer: int
