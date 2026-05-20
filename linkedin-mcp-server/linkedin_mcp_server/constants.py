"""Project-wide constants.

Per-tool timeouts
-----------------
Each tool has its own timeout tuned to its worst-case runtime:

  TOOL_TIMEOUT_SECONDS_FAST   — quick single-page reads (job details, inbox)
  TOOL_TIMEOUT_SECONDS        — default for most tools (profile scrape, search)
  TOOL_TIMEOUT_SECONDS_SLOW   — multi-page searches that can load 10 pages

Override any of these via the corresponding environment variable:
  LINKEDIN_TIMEOUT_FAST_S, LINKEDIN_TIMEOUT_DEFAULT_S, LINKEDIN_TIMEOUT_SLOW_S
"""

import os

# Fast: single-page reads — job details, get_conversation, send_message, etc.
TOOL_TIMEOUT_SECONDS_FAST: float = float(
    os.environ.get("LINKEDIN_TIMEOUT_FAST_S", "60")
)

# Default: profile scraping with a handful of sections, single-page searches.
TOOL_TIMEOUT_SECONDS: float = float(
    os.environ.get("LINKEDIN_TIMEOUT_DEFAULT_S", "120")
)

# Slow: multi-page searches (search_jobs max_pages=10, search_people max_pages=10).
# 10 pages × ~8 s/page + nav delays = ~120 s minimum; 180 s gives headroom.
TOOL_TIMEOUT_SECONDS_SLOW: float = float(
    os.environ.get("LINKEDIN_TIMEOUT_SLOW_S", "180")
)
