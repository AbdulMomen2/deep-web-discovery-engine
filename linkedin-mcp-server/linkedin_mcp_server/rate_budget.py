"""Proactive per-worker rate-limit budget.

Problem
-------
The old ``detect_rate_limit`` only fires *after* LinkedIn has already served
a checkpoint or error page — reactive, not proactive.  By then the account
may already be flagged.

Solution
--------
``RateLimitBudget`` tracks every request made by a worker and enforces:

1. **Minimum inter-request gap** — no two requests from the same worker
   can be closer than ``min_gap_s`` seconds.  This prevents burst patterns
   that look like automation even if each individual request looks human.

2. **Hourly request cap** — if the worker has made ``max_per_hour`` requests
   in the last 60 minutes, it sleeps until the oldest request falls outside
   the window.  This keeps the per-account velocity below LinkedIn's
   statistical anomaly threshold.

3. **Exponential backoff on detected rate limits** — when ``record_rate_limit``
   is called (triggered by the existing ``detect_rate_limit`` check), the
   budget enters a cooldown that doubles on each consecutive hit, up to a
   configurable maximum.

4. **Jitter on all waits** — every sleep is ±20 % randomised so workers
   don't all wake up at the same moment.

Usage
-----
In ``Worker.acquire()`` / before each navigation::

    await worker.budget.wait_if_needed()
    # ... do the request ...
    worker.budget.record_request()

On a detected rate limit::

    worker.budget.record_rate_limit()
    await worker.budget.wait_if_needed()
"""

from __future__ import annotations

import asyncio
import collections
import logging
import random
import time

from linkedin_mcp_server.timing import TimingProfile, min_request_gap, max_requests_per_hour

logger = logging.getLogger(__name__)

# Maximum cooldown cap (seconds) regardless of backoff multiplier
_MAX_COOLDOWN_S = 1800.0  # 30 minutes

# Base cooldown on first rate-limit detection (seconds)
_BASE_COOLDOWN_S = 60.0

# Jitter fraction applied to every sleep (±this fraction of the sleep duration)
_JITTER_FRACTION = 0.20


def _jitter(duration: float) -> float:
    """Apply ±JITTER_FRACTION randomness to a duration."""
    return duration * random.uniform(1.0 - _JITTER_FRACTION, 1.0 + _JITTER_FRACTION)


class RateLimitBudget:
    """Proactive rate-limit budget for one worker.

    Args:
        worker_id:   Worker index (for log messages).
        profile:     Timing profile that sets the gap and hourly cap defaults.
        min_gap_s:   Override minimum inter-request gap (seconds).
        max_per_hour: Override maximum requests per rolling hour.
    """

    def __init__(
        self,
        worker_id: int,
        profile: TimingProfile = TimingProfile.BALANCED,
        *,
        min_gap_s: float | None = None,
        max_per_hour: int | None = None,
    ) -> None:
        self._worker_id = worker_id
        self._profile = profile
        self._min_gap_s = min_gap_s if min_gap_s is not None else min_request_gap(profile)
        self._max_per_hour = max_per_hour if max_per_hour is not None else max_requests_per_hour(profile)

        # Ring buffer of monotonic timestamps for the last N requests
        self._request_times: collections.deque[float] = collections.deque()

        # Monotonic timestamp of the last completed request
        self._last_request_at: float = 0.0

        # Cooldown state
        self._cooldown_until: float = 0.0
        self._consecutive_rate_limits: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def update_profile(self, profile: TimingProfile) -> None:
        """Update the timing profile (and derived defaults) at runtime."""
        self._profile = profile
        self._min_gap_s = min_request_gap(profile)
        self._max_per_hour = max_requests_per_hour(profile)

    async def wait_if_needed(self) -> None:
        """Block until this worker is allowed to make the next request.

        Enforces (in order):
        1. Active cooldown from a detected rate limit.
        2. Minimum inter-request gap.
        3. Hourly request cap.
        """
        now = time.monotonic()

        # 1. Active cooldown
        if now < self._cooldown_until:
            wait = _jitter(self._cooldown_until - now)
            logger.info(
                "Worker %d in rate-limit cooldown — waiting %.1fs",
                self._worker_id, wait,
            )
            await asyncio.sleep(wait)
            now = time.monotonic()

        # 2. Minimum inter-request gap
        if self._last_request_at > 0:
            elapsed = now - self._last_request_at
            if elapsed < self._min_gap_s:
                gap = _jitter(self._min_gap_s - elapsed)
                logger.debug(
                    "Worker %d enforcing min gap — sleeping %.2fs",
                    self._worker_id, gap,
                )
                await asyncio.sleep(gap)
                now = time.monotonic()

        # 3. Hourly cap — drop requests older than 60 minutes
        cutoff = now - 3600.0
        while self._request_times and self._request_times[0] < cutoff:
            self._request_times.popleft()

        if len(self._request_times) >= self._max_per_hour:
            # Wait until the oldest request in the window is >1 hour old
            oldest = self._request_times[0]
            wait = _jitter(oldest + 3600.0 - now + 1.0)
            logger.warning(
                "Worker %d hit hourly cap (%d/%d) — waiting %.1fs",
                self._worker_id, len(self._request_times), self._max_per_hour, wait,
            )
            await asyncio.sleep(wait)

    def record_request(self) -> None:
        """Call immediately after a successful request completes."""
        now = time.monotonic()
        self._last_request_at = now
        self._request_times.append(now)
        # Keep the deque bounded to avoid unbounded memory growth
        if len(self._request_times) > self._max_per_hour * 2:
            self._request_times.popleft()

    def record_rate_limit(self, suggested_wait_s: int = 60) -> None:
        """Call when ``detect_rate_limit`` raises ``RateLimitError``.

        Triggers exponential backoff: each consecutive rate limit doubles
        the cooldown, up to ``_MAX_COOLDOWN_S``.

        Args:
            suggested_wait_s: The ``suggested_wait_time`` from ``RateLimitError``.
        """
        self._consecutive_rate_limits += 1
        backoff = min(
            _MAX_COOLDOWN_S,
            max(float(suggested_wait_s), _BASE_COOLDOWN_S)
            * (2 ** (self._consecutive_rate_limits - 1)),
        )
        self._cooldown_until = time.monotonic() + backoff
        logger.warning(
            "Worker %d rate-limited (hit #%d) — cooldown %.0fs",
            self._worker_id, self._consecutive_rate_limits, backoff,
        )

    def record_success(self) -> None:
        """Call after a clean, non-rate-limited response to reset backoff."""
        self._consecutive_rate_limits = 0

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    @property
    def requests_this_hour(self) -> int:
        """Number of requests made in the last 60 minutes."""
        cutoff = time.monotonic() - 3600.0
        return sum(1 for t in self._request_times if t >= cutoff)

    @property
    def in_cooldown(self) -> bool:
        """True if the worker is currently in a rate-limit cooldown."""
        return time.monotonic() < self._cooldown_until

    @property
    def cooldown_remaining_s(self) -> float:
        """Seconds remaining in the current cooldown (0 if not in cooldown)."""
        return max(0.0, self._cooldown_until - time.monotonic())

    def status(self) -> dict:
        """Return a serialisable status dict for diagnostics."""
        return {
            "worker_id": self._worker_id,
            "profile": self._profile.value,
            "requests_this_hour": self.requests_this_hour,
            "max_per_hour": self._max_per_hour,
            "min_gap_s": self._min_gap_s,
            "in_cooldown": self.in_cooldown,
            "cooldown_remaining_s": round(self.cooldown_remaining_s, 1),
            "consecutive_rate_limits": self._consecutive_rate_limits,
        }
