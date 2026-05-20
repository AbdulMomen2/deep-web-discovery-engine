"""Timing profiles for human-like browser interaction.

The core tension at scale is:
  - STEALTH mode: maximally human-like, slow, hard to detect
  - FAST mode:    minimal delays, high throughput, higher detection risk
  - BALANCED:     default — reasonable throughput with meaningful randomness

Each profile is a multiplier applied to every delay in ``human_input.py``
and ``core/utils.py``.  The profile is set per-worker so different workers
in the same pool can run at different speeds (e.g. one stealth worker for
sensitive actions, several fast workers for bulk reads).

Usage
-----
Set via environment variable::

    LINKEDIN_TIMING_PROFILE=fast   # or stealth, balanced

Or per-worker in code::

    worker.timing = TimingProfile.FAST

The active profile is read by ``get_delay_multiplier()`` which is called
from every sleep site.
"""

from __future__ import annotations

import os
import random
from enum import Enum


class TimingProfile(str, Enum):
    """Controls the speed/stealth tradeoff for browser interactions.

    STEALTH   Full human simulation. All Bézier paths, micro-drifts, neutral
              parking, and typo pauses are active at 100 % duration.
              Throughput: ~1–2 actions/min.

    BALANCED  Default. Delays scaled to ~60 % of STEALTH. Randomness is
              preserved but pauses are shorter. Neutral parking probability
              drops from 20 % to 10 %.
              Throughput: ~3–5 actions/min.

    FAST      Minimal delays (~25 % of STEALTH). Neutral parking disabled.
              Micro-drift disabled. Typo rate halved. Use only for bulk
              read-only scraping where detection risk is accepted.
              Throughput: ~8–15 actions/min.
    """

    STEALTH = "stealth"
    BALANCED = "balanced"
    FAST = "fast"


# ---------------------------------------------------------------------------
# Per-profile constants
# ---------------------------------------------------------------------------

# (base_multiplier, jitter_fraction)
# Actual multiplier = gauss(base, base * jitter), clamped to [base*0.5, base*2]
_PROFILE_PARAMS: dict[TimingProfile, tuple[float, float]] = {
    TimingProfile.STEALTH:  (1.00, 0.20),
    TimingProfile.BALANCED: (0.60, 0.18),
    TimingProfile.FAST:     (0.25, 0.12),
}

# Probability of visiting a neutral "reading" area before a click
_NEUTRAL_PARK_CHANCE: dict[TimingProfile, float] = {
    TimingProfile.STEALTH:  0.20,
    TimingProfile.BALANCED: 0.10,
    TimingProfile.FAST:     0.00,
}

# Whether idle micro-drift is active between actions
_MICRO_DRIFT_ENABLED: dict[TimingProfile, bool] = {
    TimingProfile.STEALTH:  True,
    TimingProfile.BALANCED: True,
    TimingProfile.FAST:     False,
}

# Typo rate multiplier (applied on top of the base typo_rate argument)
_TYPO_RATE_FACTOR: dict[TimingProfile, float] = {
    TimingProfile.STEALTH:  1.0,
    TimingProfile.BALANCED: 0.7,
    TimingProfile.FAST:     0.3,
}

# Inter-request minimum gap (seconds) enforced by the rate budget
_MIN_REQUEST_GAP: dict[TimingProfile, float] = {
    TimingProfile.STEALTH:  8.0,
    TimingProfile.BALANCED: 4.0,
    TimingProfile.FAST:     1.5,
}

# Maximum requests per hour before the worker self-throttles
_MAX_REQUESTS_PER_HOUR: dict[TimingProfile, int] = {
    TimingProfile.STEALTH:  30,
    TimingProfile.BALANCED: 60,
    TimingProfile.FAST:     120,
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def resolve_profile(value: str | TimingProfile | None = None) -> TimingProfile:
    """Resolve a profile from a string, enum, or environment variable.

    Priority: explicit *value* > ``LINKEDIN_TIMING_PROFILE`` env var > BALANCED.
    """
    if isinstance(value, TimingProfile):
        return value
    raw = (value or os.environ.get("LINKEDIN_TIMING_PROFILE", "")).strip().lower()
    try:
        return TimingProfile(raw)
    except ValueError:
        return TimingProfile.BALANCED


def get_delay_multiplier(profile: TimingProfile) -> float:
    """Return a randomised delay multiplier for the given profile.

    Each call returns a slightly different value so consecutive delays
    don't form a detectable pattern even within the same profile.
    """
    base, jitter = _PROFILE_PARAMS[profile]
    raw = random.gauss(base, base * jitter)
    return max(base * 0.5, min(base * 2.0, raw))


def neutral_park_chance(profile: TimingProfile) -> float:
    """Probability of visiting a neutral area before a click."""
    return _NEUTRAL_PARK_CHANCE[profile]


def micro_drift_enabled(profile: TimingProfile) -> bool:
    """Whether idle micro-drift is active for this profile."""
    return _MICRO_DRIFT_ENABLED[profile]


def effective_typo_rate(base_rate: float, profile: TimingProfile) -> float:
    """Scale the base typo rate by the profile's factor."""
    return base_rate * _TYPO_RATE_FACTOR[profile]


def min_request_gap(profile: TimingProfile) -> float:
    """Minimum seconds between consecutive requests for this profile."""
    return _MIN_REQUEST_GAP[profile]


def max_requests_per_hour(profile: TimingProfile) -> int:
    """Maximum requests per hour before the worker self-throttles."""
    return _MAX_REQUESTS_PER_HOUR[profile]
