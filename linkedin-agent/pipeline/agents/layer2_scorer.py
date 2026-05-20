"""Layer 2: ICP Hard Filter & Signal Scoring

This layer:
1. Applies hard ICP constraints to eliminate non-fits immediately
2. Scores each signal using weighted recency-decay formula
3. Produces quantitative intent score for Layer 3

No AI is used - pure deterministic scoring logic.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List
from pipeline.state import LeadState, SignalScored

logger = logging.getLogger(__name__)


def recency_decay(days_ago: int | None) -> float:
    """Exponential decay function for signal recency.
    
    A signal from today is worth 1.0x.
    A signal from 60+ days ago is worth 0.05x.
    """
    if days_ago is None:
        return 0.5  # Unknown recency, apply neutral weight
    if days_ago <= 1:
        return 1.00
    if days_ago <= 3:
        return 0.95
    if days_ago <= 7:
        return 0.85
    if days_ago <= 14:
        return 0.70
    if days_ago <= 21:
        return 0.55
    if days_ago <= 30:
        return 0.40
    if days_ago <= 45:
        return 0.25
    if days_ago <= 60:
        return 0.15
    return 0.05


def icp_filter_node(state: LeadState) -> LeadState:
    """Apply hard ICP constraints to eliminate non-fits."""
    config = state["campaign_config"]["icp"]
    entity = state["entity"]
    failures: List[str] = []
    
    # Check each hard constraint
    if config.get("countries"):
        country = entity["location"]["country"]
        if country not in config["countries"]:
            failures.append(
                f"Country '{country}' not in ICP countries {config['countries']}"
            )
    
    if config.get("entity_type"):
        if entity["type"] != config["entity_type"]:
            failures.append(
                f"Entity type '{entity['type']}' does not match ICP '{config['entity_type']}'"
            )
    
    if config.get("categories"):
        category = entity["category"]
        category_match = any(
            cat.lower() in category.lower()
            for cat in config["categories"]
        )
        if not category_match:
            failures.append(
                f"Category '{category}' not in ICP categories"
            )
    
    if config.get("exclude_company_sizes"):
        company_size = entity["company"]["size"]
        if company_size in config["exclude_company_sizes"]:
            failures.append(
                f"Company size '{company_size}' is excluded"
            )
    
    if config.get("min_reviews"):
        reviews_count = entity["reputation"]["reviews_count"]
        if reviews_count < config["min_reviews"]:
            failures.append(
                f"Insufficient reviews: {reviews_count} < {config['min_reviews']}"
            )
    
    # Check custom hard constraints
    for constraint in config.get("hard_constraints", []):
        if not _check_constraint(entity, constraint):
            failures.append(constraint.get("reason", "Hard constraint failed"))
    
    if failures:
        state["icp_match"] = False
        state["icp_fail_reason"] = "; ".join(failures)
        state["should_drop"] = True
        logger.info("ICP filter FAILED: %s", state["icp_fail_reason"])
    else:
        state["icp_match"] = True
        logger.info("ICP filter PASSED")
    
    return state


def signal_scorer_node(state: LeadState) -> LeadState:
    """Score each signal using weighted recency-decay formula."""
    config = state["campaign_config"]["scoring"]
    signals_raw = state["signals_raw"]
    signals_scored: List[SignalScored] = []
    total_score = 0.0
    
    for signal in signals_raw:
        signal_type = signal["type"]
        signal_config = config.get("signal_weights", {}).get(signal_type, {})
        
        base_weight = signal_config.get("weight", 5)
        decay = recency_decay(signal.get("recency_days"))
        final_score = base_weight * decay
        
        strength = (
            "strong" if final_score >= 25
            else "moderate" if final_score >= 10
            else "weak"
        )
        
        scored_signal: SignalScored = {
            "type": signal["type"],
            "value": signal["value"],
            "base_weight": base_weight,
            "recency_multiplier": decay,
            "final_score": round(final_score, 2),
            "strength": strength
        }
        
        signals_scored.append(scored_signal)
        total_score += final_score
    
    # Sort by final score descending
    signals_scored.sort(key=lambda x: x["final_score"], reverse=True)
    
    state["signals_scored"] = signals_scored
    state["raw_intent_score"] = round(total_score, 2)
    
    logger.info(
        "Scored %d signals, total raw intent score: %.2f",
        len(signals_scored),
        total_score
    )
    
    return state


def _check_constraint(entity: Dict[str, Any], constraint: Dict[str, Any]) -> bool:
    """Check a single hard constraint against entity."""
    field_path = constraint.get("field", "")
    operator = constraint.get("operator", "equals")
    value = constraint.get("value")
    
    # Navigate to field value
    field_value = _get_nested_field(entity, field_path)
    
    # Apply operator
    if operator == "equals":
        return field_value == value
    elif operator == "in":
        return field_value in value if isinstance(value, list) else False
    elif operator == "greater_than":
        return field_value > value if isinstance(field_value, (int, float)) else False
    elif operator == "less_than":
        return field_value < value if isinstance(field_value, (int, float)) else False
    elif operator == "contains":
        return value in str(field_value) if value else False
    
    return True


def _get_nested_field(obj: Dict[str, Any], path: str) -> Any:
    """Get nested field value from object using dot notation.
    
    Example: "entity.location.country" -> obj["entity"]["location"]["country"]
    """
    parts = path.split(".")
    current = obj
    
    for part in parts:
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    
    return current
