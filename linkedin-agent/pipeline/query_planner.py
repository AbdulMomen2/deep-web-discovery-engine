"""Query planner: breaks a single high-level search intent into many
narrow LinkedIn search queries to work around the ~1,000 result cap.

The core problem
----------------
LinkedIn's people search returns at most ~10 visible results per page and
caps total pagination at roughly 100 results per unique query.  To collect
100k+ leads you need thousands of distinct queries that together cover the
target population without triggering bot detection.

Strategy
--------
1. **Keyword expansion** — combine role titles with seniority prefixes and
   industry qualifiers to produce many narrow queries.
2. **Location expansion** — split a broad region (e.g. "United States") into
   individual cities/metros so each query targets a smaller, denser pool.
3. **Cartesian product** — every (keyword_variant × location) pair becomes
   one query.  With 20 keyword variants × 50 cities = 1,000 queries, each
   returning ~10–50 results = 10k–50k unique leads.
4. **Anti-detection spacing** — queries are shuffled so the same location is
   not hit consecutively, and the caller is expected to add delays between
   them (handled in jobs.py).

Usage
-----
    from pipeline.query_planner import QueryPlanner

    planner = QueryPlanner()
    queries = planner.plan(
        base_keywords="software engineer",
        locations=["San Francisco", "New York", "Austin"],
        seniority_levels=["senior", "lead", "staff"],
        max_queries=500,
    )
    # → [{"keywords": "senior software engineer", "location": "San Francisco"}, ...]

    # Or use a preset region:
    queries = planner.plan_region(
        base_keywords="product manager",
        region="us_major_cities",
        max_queries=300,
    )
"""

from __future__ import annotations

import itertools
import logging
import random
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Built-in location presets
# ---------------------------------------------------------------------------

_REGIONS: dict[str, list[str]] = {
    "us_major_cities": [
        "New York", "Los Angeles", "Chicago", "Houston", "Phoenix",
        "Philadelphia", "San Antonio", "San Diego", "Dallas", "San Jose",
        "Austin", "Jacksonville", "Fort Worth", "Columbus", "Charlotte",
        "Indianapolis", "San Francisco", "Seattle", "Denver", "Nashville",
        "Oklahoma City", "El Paso", "Washington DC", "Las Vegas", "Louisville",
        "Memphis", "Portland", "Baltimore", "Milwaukee", "Albuquerque",
        "Tucson", "Fresno", "Sacramento", "Mesa", "Kansas City",
        "Atlanta", "Omaha", "Colorado Springs", "Raleigh", "Miami",
        "Minneapolis", "Tampa", "New Orleans", "Cleveland", "Bakersfield",
        "Honolulu", "Anaheim", "Aurora", "Santa Ana", "Corpus Christi",
    ],
    "us_tech_hubs": [
        "San Francisco", "San Jose", "Seattle", "Austin", "New York",
        "Boston", "Los Angeles", "Denver", "Chicago", "Atlanta",
        "Raleigh", "Washington DC", "Portland", "Salt Lake City", "Miami",
        "Dallas", "Minneapolis", "Pittsburgh", "Philadelphia", "Detroit",
    ],
    "uk_cities": [
        "London", "Manchester", "Birmingham", "Leeds", "Glasgow",
        "Sheffield", "Bradford", "Edinburgh", "Liverpool", "Bristol",
        "Cardiff", "Leicester", "Coventry", "Nottingham", "Newcastle",
        "Belfast", "Brighton", "Southampton", "Oxford", "Cambridge",
    ],
    "eu_major_cities": [
        "Berlin", "Paris", "Amsterdam", "Madrid", "Barcelona",
        "Munich", "Hamburg", "Frankfurt", "Vienna", "Zurich",
        "Stockholm", "Copenhagen", "Oslo", "Helsinki", "Brussels",
        "Milan", "Rome", "Warsaw", "Prague", "Budapest",
        "Lisbon", "Dublin", "Rotterdam", "Lyon", "Cologne",
    ],
    "apac_cities": [
        "Singapore", "Sydney", "Melbourne", "Tokyo", "Seoul",
        "Hong Kong", "Shanghai", "Beijing", "Bangalore", "Mumbai",
        "Delhi", "Jakarta", "Kuala Lumpur", "Bangkok", "Manila",
        "Auckland", "Brisbane", "Perth", "Taipei", "Ho Chi Minh City",
    ],
    "global_top50": [
        "New York", "London", "Tokyo", "Paris", "Singapore",
        "Los Angeles", "Chicago", "San Francisco", "Sydney", "Toronto",
        "Berlin", "Amsterdam", "Seoul", "Hong Kong", "Dubai",
        "Mumbai", "Bangalore", "Shanghai", "Beijing", "São Paulo",
        "Mexico City", "Buenos Aires", "Madrid", "Barcelona", "Milan",
        "Stockholm", "Copenhagen", "Oslo", "Zurich", "Vienna",
        "Brussels", "Dublin", "Warsaw", "Prague", "Budapest",
        "Melbourne", "Auckland", "Johannesburg", "Cairo", "Lagos",
        "Nairobi", "Istanbul", "Tel Aviv", "Riyadh", "Karachi",
        "Jakarta", "Manila", "Bangkok", "Kuala Lumpur", "Ho Chi Minh City",
    ],
}

# ---------------------------------------------------------------------------
# Built-in seniority prefixes
# ---------------------------------------------------------------------------

_SENIORITY_PREFIXES: dict[str, list[str]] = {
    "all": [
        "", "junior", "mid-level", "senior", "lead", "staff", "principal",
        "director of", "head of", "vp of", "chief",
    ],
    "ic": ["", "junior", "mid-level", "senior", "lead", "staff", "principal"],
    "leadership": ["senior", "lead", "staff", "principal", "director of", "head of", "vp of"],
    "entry": ["", "junior", "associate", "entry-level"],
    "none": [""],
}

# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------


class QueryPlanner:
    """Generates a list of LinkedIn search query dicts from a high-level intent."""

    def plan(
        self,
        base_keywords: str,
        locations: list[str] | None = None,
        seniority_levels: list[str] | None = None,
        extra_keyword_variants: list[str] | None = None,
        max_queries: int = 1000,
        shuffle: bool = True,
        seed: int | None = 42,
    ) -> list[dict[str, Any]]:
        """Generate a list of query dicts from a base keyword + expansions.

        Args:
            base_keywords:          Core role/skill string, e.g. "software engineer".
            locations:              List of location strings.  If None, queries
                                    have no location filter (global).
            seniority_levels:       Prefixes to prepend to base_keywords.
                                    e.g. ["senior", "lead"].  Use [""] for none.
            extra_keyword_variants: Additional full keyword strings to include
                                    alongside the seniority-expanded ones.
            max_queries:            Hard cap on the number of queries returned.
            shuffle:                Randomise query order to avoid consecutive
                                    same-location hits (anti-detection).
            seed:                   Random seed for reproducible shuffles.

        Returns:
            List of dicts: [{"keywords": "...", "location": "..."}, ...]
            Queries without a location omit the "location" key.
        """
        # Build keyword variants
        prefixes = seniority_levels if seniority_levels is not None else [""]
        keyword_variants: list[str] = []
        seen_kw: set[str] = set()
        for prefix in prefixes:
            kw = f"{prefix} {base_keywords}".strip() if prefix else base_keywords
            if kw not in seen_kw:
                seen_kw.add(kw)
                keyword_variants.append(kw)
        for extra in (extra_keyword_variants or []):
            if extra not in seen_kw:
                seen_kw.add(extra)
                keyword_variants.append(extra)

        # Build location list
        loc_list: list[str | None] = list(locations) if locations else [None]

        # Cartesian product
        queries: list[dict[str, Any]] = []
        for kw, loc in itertools.product(keyword_variants, loc_list):
            q: dict[str, Any] = {"keywords": kw}
            if loc:
                q["location"] = loc
            queries.append(q)

        if shuffle:
            rng = random.Random(seed)
            rng.shuffle(queries)

        queries = queries[:max_queries]
        logger.info(
            "[planner] Generated %d queries (%d keyword variants × %d locations, "
            "capped at %d)",
            len(queries),
            len(keyword_variants),
            len(loc_list),
            max_queries,
        )
        return queries

    def plan_region(
        self,
        base_keywords: str,
        region: str,
        seniority_levels: list[str] | None = None,
        extra_keyword_variants: list[str] | None = None,
        max_queries: int = 1000,
        shuffle: bool = True,
        seed: int | None = 42,
    ) -> list[dict[str, Any]]:
        """Convenience wrapper: use a named region preset for locations.

        Available regions: us_major_cities, us_tech_hubs, uk_cities,
        eu_major_cities, apac_cities, global_top50.
        """
        locations = _REGIONS.get(region)
        if locations is None:
            available = list(_REGIONS.keys())
            raise ValueError(
                f"Unknown region {region!r}. Available: {available}"
            )
        return self.plan(
            base_keywords=base_keywords,
            locations=locations,
            seniority_levels=seniority_levels,
            extra_keyword_variants=extra_keyword_variants,
            max_queries=max_queries,
            shuffle=shuffle,
            seed=seed,
        )

    @staticmethod
    def available_regions() -> list[str]:
        return list(_REGIONS.keys())

    @staticmethod
    def region_cities(region: str) -> list[str]:
        cities = _REGIONS.get(region)
        if cities is None:
            raise ValueError(f"Unknown region: {region!r}")
        return list(cities)

    def estimate_leads(
        self,
        base_keywords: str,
        locations: list[str] | None = None,
        seniority_levels: list[str] | None = None,
        results_per_query: int = 10,
        max_queries: int = 1000,
    ) -> dict[str, int]:
        """Estimate how many leads a plan would produce (before dedup)."""
        queries = self.plan(
            base_keywords=base_keywords,
            locations=locations,
            seniority_levels=seniority_levels,
            max_queries=max_queries,
            shuffle=False,
        )
        return {
            "queries": len(queries),
            "estimated_leads_before_dedup": len(queries) * results_per_query,
            "results_per_query": results_per_query,
        }
