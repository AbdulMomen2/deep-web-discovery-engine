
"""Lead generation pipeline jobs.

Each function calls MCP tools directly (no LLM in the hot path).
The LLM parser runs once per record at the end — optional, cheap.
Results are automatically saved to organised output folders via output_manager.

Scale additions (fixes for 100k+ leads)
----------------------------------------
1. LeadStore deduplication  — every scraped username is recorded in SQLite.
   Re-runs and overlapping searches skip already-seen profiles automatically.

2. Bulk job checkpointing   — bulk_search_and_scrape() creates a persistent
   job in the DB with a pre-populated query queue.  If the process crashes,
   resume with the same job_id and it picks up from the next pending query.

3. Query planner integration — bulk_search_and_scrape() accepts a list of
   pre-planned queries (from QueryPlanner) so a single call can drive
   thousands of narrow searches across keyword × location combinations.

4. Parallel profile scraping — within each search result batch, profiles are
   scraped concurrently (up to SCRAPE_CONCURRENCY at a time) instead of
   sequentially, multiplying throughput by the number of MCP workers.

5. Sidebar graph traversal  — optionally expand each scraped profile's
   "People you may know" sidebar to discover additional leads organically,
   mimicking natural browsing behaviour.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from pipeline.mcp_client import call_tool
from pipeline import parser as llm_parser
import pipeline.output_manager as output_mgr
from pipeline.lead_store import get_store
from pipeline import post_parser

logger = logging.getLogger(__name__)

# Default sections — covers all key profile data within the 90s MCP timeout.
_DEFAULT_PERSON_SECTIONS = "experience,education,contact_info,skills,certifications,about"

# Max concurrent profile scrapes within a single batch.
# The MCP server's WorkerPool gates actual browser concurrency; this just
# controls how many asyncio tasks we fire at once from the agent side.
# Keep this <= number of MCP worker accounts to avoid queue starvation.
SCRAPE_CONCURRENCY = int(__import__("os").environ.get("SCRAPE_CONCURRENCY", "5"))

# Inter-query delay range (seconds) — randomised to avoid burst patterns.
# Applied between consecutive search_people calls in bulk mode.
_QUERY_DELAY_MIN = float(__import__("os").environ.get("QUERY_DELAY_MIN", "8"))
_QUERY_DELAY_MAX = float(__import__("os").environ.get("QUERY_DELAY_MAX", "18"))

# Inter-profile delay within a batch (seconds) — only used in sequential mode.
_PROFILE_DELAY_DEFAULT = 3.0


# ---------------------------------------------------------------------------
# URL / identifier helpers
# ---------------------------------------------------------------------------

def _username_from_input(value: str) -> str:
    """Accept either a LinkedIn profile URL or a bare username and return the slug."""
    value = value.strip()
    m = re.search(r"linkedin\.com/in/([^/?#\s]+)", value)
    if m:
        return m.group(1).rstrip("/")
    if re.search(r"linkedin\.com/", value):
        raise ValueError(
            f"Not a valid LinkedIn person profile URL: {value!r}. "
            "Expected a URL like https://www.linkedin.com/in/williamhgates/ "
            "or a bare username like 'williamhgates'."
        )
    return value.rstrip("/")


def _company_from_input(value: str) -> str:
    """Accept a LinkedIn company/school/showcase URL or bare slug."""
    value = value.strip()
    m = re.search(r"linkedin\.com/(?:company|school|showcase)/([^/?#\s]+)", value)
    if m:
        return m.group(1).rstrip("/")
    if re.search(r"linkedin\.com/", value):
        raise ValueError(
            f"Not a valid LinkedIn company/school/showcase URL: {value!r}."
        )
    return value.rstrip("/")


def _job_id_from_input(value: str) -> str:
    """Accept either a LinkedIn job URL or a bare job ID."""
    m = re.search(r"/jobs/view/(\d+)", value)
    if m:
        return m.group(1)
    return value.strip()


# ---------------------------------------------------------------------------
# Reference extraction helpers
# ---------------------------------------------------------------------------

def _extract_person_usernames(search_result: Any) -> list[str]:
    """Extract /in/slug usernames from a search_people result using three
    independent strategies.  Results are merged and deduplicated.

    Strategy 1 — Typed references (primary, most reliable)
        The MCP server returns structured references with kind='person'.
        Each has a clean /in/slug URL.  This is the preferred path.

    Strategy 2 — All reference URLs (secondary)
        Walk every reference regardless of kind and extract any /in/ path.
        Catches cases where the MCP server mis-classifies a person link.

    Strategy 3 — Raw text regex (fallback)
        Scan the raw section text for linkedin.com/in/slug patterns.
        Catches cases where references are missing entirely.

    Extraction quality is logged so silent failures are visible in the
    SSE log stream.  A zero-result warning fires when all strategies fail.
    """
    seen: set[str] = set()
    results_by_strategy: dict[str, list[str]] = {
        "typed_refs": [],
        "all_refs": [],
        "raw_text": [],
    }

    if not isinstance(search_result, dict):
        logger.warning("[extract] search_result is not a dict: %s", type(search_result))
        return []

    # ── Strategy 1 & 2: references ──────────────────────────────────────────
    refs = search_result.get("references", {})
    all_refs: list[dict] = []
    if isinstance(refs, dict):
        for section_refs in refs.values():
            if isinstance(section_refs, list):
                all_refs.extend(section_refs)
    elif isinstance(refs, list):
        all_refs = refs

    for ref in all_refs:
        if not isinstance(ref, dict):
            continue
        url = ref.get("url", "")
        slug = _slug_from_linkedin_url(url)
        if not slug:
            continue
        # Strategy 1: typed person references
        if ref.get("kind") == "person":
            if slug not in seen:
                seen.add(slug)
                results_by_strategy["typed_refs"].append(slug)
        # Strategy 2: any reference with an /in/ URL
        elif slug not in seen:
            seen.add(slug)
            results_by_strategy["all_refs"].append(slug)

    # ── Strategy 3: raw text regex ───────────────────────────────────────────
    sections = search_result.get("sections", {})
    raw_text = "\n".join(sections.values()) if isinstance(sections, dict) else ""
    if raw_text:
        for m in re.finditer(r"linkedin\.com/in/([a-zA-Z0-9_-]{3,60})(?:[/?#\s]|$)", raw_text):
            slug = m.group(1).rstrip("/")
            if slug and slug not in seen:
                seen.add(slug)
                results_by_strategy["raw_text"].append(slug)

    # ── Merge in strategy priority order ────────────────────────────────────
    merged: list[str] = (
        results_by_strategy["typed_refs"]
        + results_by_strategy["all_refs"]
        + results_by_strategy["raw_text"]
    )

    # ── Quality logging ──────────────────────────────────────────────────────
    total = len(merged)
    if total == 0:
        logger.warning(
            "[extract] ZERO usernames extracted. "
            "typed_refs=%d all_refs=%d raw_text=%d  "
            "references_present=%s sections_present=%s",
            len(results_by_strategy["typed_refs"]),
            len(results_by_strategy["all_refs"]),
            len(results_by_strategy["raw_text"]),
            bool(all_refs),
            bool(raw_text),
        )
    else:
        logger.info(
            "[extract] %d usernames: typed_refs=%d all_refs=%d raw_text=%d",
            total,
            len(results_by_strategy["typed_refs"]),
            len(results_by_strategy["all_refs"]),
            len(results_by_strategy["raw_text"]),
        )

    return merged


def _extract_job_ids_from_refs(search_result: Any) -> list[str]:
    """Extract job IDs from job-kind references as a fallback."""
    job_ids: list[str] = []
    seen: set[str] = set()
    if not isinstance(search_result, dict):
        return job_ids
    refs = search_result.get("references", {})
    all_refs: list[dict] = []
    if isinstance(refs, dict):
        for v in refs.values():
            if isinstance(v, list):
                all_refs.extend(v)
    elif isinstance(refs, list):
        all_refs = refs
    for ref in all_refs:
        if not isinstance(ref, dict):
            continue
        url = ref.get("url", "")
        m = re.search(r"/jobs/view/(\d+)", url)
        if m:
            jid = m.group(1)
            if jid not in seen:
                seen.add(jid)
                job_ids.append(jid)
    return job_ids


def _slug_from_linkedin_url(url: str) -> str | None:
    """Extract username slug from a LinkedIn /in/ URL."""
    m = re.search(r"/in/([^/?#\s]+)", url)
    if m:
        slug = m.group(1).rstrip("/")
        if slug and len(slug) > 1 and not slug.startswith("?"):
            return slug
    return None


# ---------------------------------------------------------------------------
# Person / lead scraping
# ---------------------------------------------------------------------------

async def scrape_person(
    username: str,
    sections: str = _DEFAULT_PERSON_SECTIONS,
    parse: bool = True,
    max_scrolls: int | None = None,
    search_term: str | None = None,
    save: bool = True,
    model: str | None = None,
    job_id: str | None = None,
    _store=None,
) -> dict[str, Any]:
    """Scrape a single LinkedIn profile.

    Deduplication: if the username is already in the LeadStore it is skipped
    immediately without making any network request.
    """
    store = _store or get_store()

    try:
        username = _username_from_input(username)
    except ValueError as e:
        logger.error("[person] Invalid input: %s", e)
        return {
            "username": username, "url": "", "raw": {}, "structured": {},
            "section_errors": {}, "error": str(e), "skipped": False,
        }

    # --- Deduplication check ---
    if store.is_seen(username):
        logger.info("[person] SKIP (already scraped): %s", username)
        return {
            "username": username,
            "url": f"https://www.linkedin.com/in/{username}/",
            "raw": {}, "structured": {}, "section_errors": {},
            "error": None, "skipped": True,
        }

    logger.info("[person] Scraping: %s  sections=%s", username, sections)
    try:
        kwargs: dict[str, Any] = {"linkedin_username": username, "sections": sections}
        if max_scrolls is not None:
            kwargs["max_scrolls"] = max_scrolls

        result = await call_tool("get_person_profile", **kwargs)

        if not isinstance(result, dict):
            raise ValueError(f"Unexpected result type: {type(result)}")

        raw_sections: dict[str, str] = result.get("sections", {})
        section_errors: dict = result.get("section_errors", {})

        if section_errors:
            logger.warning("[person] %s section errors: %s", username, list(section_errors))

        # ── OPTIMIZED PARSING: Use only structured parser (no comprehensive) ──
        structured: dict[str, Any] = {}
        if parse and raw_sections:
            try:
                structured = await llm_parser.parse_person(raw_sections, model=model)
            except Exception as parse_err:
                from pipeline.token_tracker import BudgetExceededError
                if isinstance(parse_err, BudgetExceededError):
                    logger.warning(
                        "[person] %s — LLM budget cap hit, saving raw data without parsing",
                        username,
                    )
                else:
                    logger.warning("[person] %s — parse failed: %s", username, parse_err)

        posts_raw = raw_sections.pop("posts", None)

        profile_url = result.get("url", f"https://www.linkedin.com/in/{username}/")
        record: dict[str, Any] = {
            "username": username,
            "url": profile_url,
            "raw": raw_sections,
            "structured": structured,
            "section_errors": section_errors,
            "error": None,
            "skipped": False,
        }

        term = search_term or username
        if save:
            output_mgr.save_person_profile(term, record)
            if posts_raw:
                # Parse posts without raw preservation
                parsed_posts = await post_parser.parse_post(posts_raw, model=model, preserve_raw=False)
                output_mgr.save_posts(term, username, parsed_posts)
                record["posts_saved"] = True
                record["posts_count"] = len(parsed_posts)

        # --- Mark as seen in store ---
        store.mark_seen(username, url=profile_url, job_id=job_id, status="ok")
        if job_id:
            store.update_job_progress(job_id, done_leads=1, total_leads_delta=0)

        record["output_folder"] = output_mgr.output_root()
        return record

    except Exception as e:
        logger.error("[person] FAILED %s: %s", username, e, exc_info=True)
        store.mark_seen(
            username,
            url=f"https://www.linkedin.com/in/{username}/",
            job_id=job_id,
            status="error",
            error=str(e),
        )
        if job_id:
            store.update_job_progress(job_id, failed_leads=1)
            # Enqueue for automatic retry (attempt 1)
            store.enqueue_retry(
                job_id=job_id,
                username=username,
                url=f"https://www.linkedin.com/in/{username}/",
                error=str(e),
                attempt=1,
            )
        return {
            "username": username,
            "url": f"https://www.linkedin.com/in/{username}/",
            "raw": {}, "structured": {}, "section_errors": {},
            "error": str(e), "skipped": False,
        }


async def scrape_people_batch(
    usernames: list[str],
    sections: str = _DEFAULT_PERSON_SECTIONS,
    parse: bool = True,
    delay_between_s: float = _PROFILE_DELAY_DEFAULT,
    search_term: str | None = None,
    save: bool = True,
    model: str | None = None,
    job_id: str | None = None,
    concurrent: bool = False,
) -> list[dict[str, Any]]:
    """Scrape multiple profiles with deduplication.

    concurrent=True fires up to SCRAPE_CONCURRENCY requests in parallel
    (recommended when the MCP server has multiple worker accounts).
    concurrent=False (default) keeps the original sequential behaviour.
    """
    store = get_store()

    if search_term:
        term = search_term
    elif usernames:
        try:
            term = _username_from_input(usernames[0])
        except ValueError:
            term = re.sub(r"[^\w\-]", "_", usernames[0])[:40] or "batch"
    else:
        term = "batch"

    # Filter already-seen before doing any work
    new_usernames = store.filter_unseen(
        [_username_from_input(u) if "/" in u else u for u in usernames]
    )
    skipped = len(usernames) - len(new_usernames)
    if skipped:
        logger.info("[batch] Skipping %d already-scraped profiles", skipped)

    results: list[dict[str, Any]] = []

    if concurrent:
        sem = asyncio.Semaphore(SCRAPE_CONCURRENCY)

        async def _scrape_one(u: str) -> dict[str, Any]:
            async with sem:
                return await scrape_person(
                    u, sections=sections, parse=parse,
                    search_term=term, save=False, model=model,
                    job_id=job_id, _store=store,
                )

        tasks = [asyncio.create_task(_scrape_one(u)) for u in new_usernames]
        results = list(await asyncio.gather(*tasks))
    else:
        for i, username in enumerate(new_usernames):
            if i > 0:
                await asyncio.sleep(delay_between_s)
            result = await scrape_person(
                username, sections=sections, parse=parse,
                search_term=term, save=False, model=model,
                job_id=job_id, _store=store,
            )
            results.append(result)
            logger.info("[batch] Progress: %d/%d", i + 1, len(new_usernames))

    if save and results:
        non_skipped = [r for r in results if not r.get("skipped")]
        if non_skipped:
            output_mgr.save_people_batch(term, non_skipped)

    return results


# ---------------------------------------------------------------------------
# Single search + scrape (unchanged API, dedup added)
# ---------------------------------------------------------------------------

async def search_and_scrape(
    keywords: str,
    location: str | None = None,
    sections: str = _DEFAULT_PERSON_SECTIONS,
    parse: bool = True,
    max_results: int = 10,
    delay_between_s: float = 4.0,
    save: bool = True,
    model: str | None = None,
    job_id: str | None = None,
    concurrent: bool = False,
) -> dict[str, Any]:
    """Search LinkedIn for people then scrape each profile.

    Deduplication is applied: profiles already in the LeadStore are skipped.
    max_results is no longer capped at 50 — pass any value, but note that
    LinkedIn's search returns at most ~10–50 results per query regardless.
    """
    logger.info(
        "[search-people] keywords=%r location=%r max=%d", keywords, location, max_results
    )
    term = keywords
    store = get_store()

    kwargs: dict[str, Any] = {"keywords": keywords}
    if location:
        kwargs["location"] = location
    search_result = await call_tool("search_people", **kwargs)

    search_raw = ""
    if isinstance(search_result, dict):
        sections_data = search_result.get("sections", {})
        search_raw = "\n".join(sections_data.values()) if sections_data else ""

    usernames = _extract_person_usernames(search_result)
    logger.info("[search-people] Found %d profile links", len(usernames))

    if not usernames:
        logger.warning(
            "[search-people] No usernames extracted. Raw refs: %s",
            search_result.get("references") if isinstance(search_result, dict) else "N/A",
        )

    usernames = usernames[:max_results]

    # Dedup before scraping
    new_usernames = store.filter_unseen(usernames)
    skipped = len(usernames) - len(new_usernames)
    if skipped:
        logger.info("[search-people] Skipping %d already-scraped profiles", skipped)

    profiles: list[dict[str, Any]] = []

    if concurrent:
        sem = asyncio.Semaphore(SCRAPE_CONCURRENCY)

        async def _scrape_one(u: str) -> dict[str, Any]:
            async with sem:
                return await scrape_person(
                    u, sections=sections, parse=parse,
                    search_term=term, save=False, model=model,
                    job_id=job_id, _store=store,
                )

        tasks = [asyncio.create_task(_scrape_one(u)) for u in new_usernames]
        profiles = list(await asyncio.gather(*tasks))
    else:
        for i, username in enumerate(new_usernames):
            if i > 0:
                await asyncio.sleep(delay_between_s)
            logger.info(
                "[search-people] Scraping %d/%d: %s", i + 1, len(new_usernames), username
            )
            profile = await scrape_person(
                username, sections=sections, parse=parse,
                search_term=term, save=False, model=model,
                job_id=job_id, _store=store,
            )
            profiles.append(profile)

    if save and profiles:
        non_skipped = [p for p in profiles if not p.get("skipped")]
        if non_skipped:
            output_mgr.save_people_batch(term, non_skipped)

    return {
        "query": keywords,
        "location": location,
        "search_raw": search_raw,
        "profiles": profiles,
        "total_scraped": len([p for p in profiles if not p.get("skipped")]),
        "total_skipped": skipped + len([p for p in profiles if p.get("skipped")]),
        "output_folder": str(output_mgr.output_root()),
    }


# ---------------------------------------------------------------------------
# Bulk search — the main 100k+ engine
# ---------------------------------------------------------------------------

async def bulk_search_and_scrape(
    queries: list[dict[str, Any]],
    sections: str = _DEFAULT_PERSON_SECTIONS,
    parse: bool = True,
    save: bool = True,
    model: str | None = None,
    job_id: str | None = None,
    concurrent: bool = True,
    sidebar_expand: bool = False,
    sidebar_depth: int = 1,
    query_delay_min: float = _QUERY_DELAY_MIN,
    query_delay_max: float = _QUERY_DELAY_MAX,
    target_leads: int | None = None,
) -> dict[str, Any]:
    """Drive thousands of search queries to collect 100k+ leads.

    This is the core scale engine.  It:
    1. Creates (or resumes) a persistent bulk job in the LeadStore.
    2. Iterates through the query queue, calling search_people for each.
    3. Deduplicates discovered usernames against the store before scraping.
    4. Scrapes profiles concurrently (up to SCRAPE_CONCURRENCY at a time).
    5. Optionally expands each profile's sidebar to discover more leads.
    6. Checkpoints progress after every query — safe to kill and resume.

    Args:
        queries:        List of query dicts from QueryPlanner.plan().
                        Each dict: {"keywords": "...", "location": "..."}.
                        Ignored if job_id refers to an existing job (resume mode).
        sections:       Profile sections to scrape.
        parse:          Run LLM parser on each profile.
        save:           Persist output to disk.
        model:          OpenAI model for parsing.
        job_id:         Resume an existing job by ID.  If None, a new job is
                        created from the queries list.
        concurrent:     Scrape profiles in parallel (recommended).
        sidebar_expand: After scraping each profile, call get_sidebar_profiles
                        to discover additional leads organically.
        sidebar_depth:  How many hops of sidebar expansion to perform (1 = direct
                        neighbours only).  Keep at 1 to avoid detection.
        query_delay_min/max: Random delay range between search queries (seconds).
        target_leads:   Stop early once this many new leads have been collected.

    Returns:
        Summary dict with job_id, total_scraped, total_skipped, store_total.
    """
    import random

    store = get_store()

    # --- Create or resume job ---
    if job_id:
        job_meta = store.resume_job(job_id)
        if job_meta is None:
            raise ValueError(f"Job {job_id!r} not found in store.")
        logger.info(
            "[bulk] Resuming job %s — %d pending queries, %d leads so far",
            job_id,
            store.pending_query_count(job_id),
            job_meta["done_leads"],
        )
    else:
        job_id = store.create_job(
            params={
                "sections": sections,
                "parse": parse,
                "concurrent": concurrent,
                "sidebar_expand": sidebar_expand,
            },
            queries=queries,
        )
        logger.info("[bulk] Created job %s with %d queries", job_id, len(queries))

    total_scraped = 0
    total_skipped = 0
    total_errors = 0
    query_count = 0

    # --- Query loop ---
    while True:
        # Check target
        if target_leads and total_scraped >= target_leads:
            logger.info("[bulk] Target of %d leads reached — stopping", target_leads)
            break

        next_q = store.next_pending_query(job_id)
        if next_q is None:
            logger.info("[bulk] All queries exhausted for job %s", job_id)
            break

        query_id, query = next_q
        keywords = query.get("keywords", "")
        location = query.get("location")

        logger.info(
            "[bulk] Query %d: keywords=%r location=%r (job=%s)",
            query_id, keywords, location, job_id,
        )

        # --- Search ---
        try:
            search_kwargs: dict[str, Any] = {"keywords": keywords}
            if location:
                search_kwargs["location"] = location
            search_result = await call_tool("search_people", **search_kwargs)
        except Exception as e:
            logger.error("[bulk] search_people failed for query %d: %s", query_id, e)
            store.mark_query_done(query_id, result_count=0, status="failed")
            query_count += 1
            await asyncio.sleep(random.uniform(query_delay_min, query_delay_max))
            continue

        # --- Extract usernames ---
        usernames = _extract_person_usernames(search_result)
        logger.info("[bulk] Query %d returned %d profile links", query_id, len(usernames))

        # --- Dedup ---
        new_usernames = store.filter_unseen(usernames)
        skipped_this = len(usernames) - len(new_usernames)
        total_skipped += skipped_this

        # Update job with newly discovered leads count
        if new_usernames:
            store.update_job_progress(
                job_id, total_leads_delta=len(new_usernames)
            )

        # --- Scrape profiles ---
        if new_usernames:
            batch_results = await scrape_people_batch(
                new_usernames,
                sections=sections,
                parse=parse,
                search_term=keywords,
                save=save,
                model=model,
                job_id=job_id,
                concurrent=concurrent,
            )
            scraped_this = len([r for r in batch_results if not r.get("skipped") and not r.get("error")])
            errors_this = len([r for r in batch_results if r.get("error") and not r.get("skipped")])
            total_scraped += scraped_this
            total_errors += errors_this

            # --- Sidebar expansion (optional) ---
            if sidebar_expand and sidebar_depth >= 1:
                sidebar_usernames: list[str] = []
                for profile in batch_results:
                    if profile.get("skipped") or profile.get("error"):
                        continue
                    uname = profile.get("username")
                    if not uname:
                        continue
                    try:
                        sidebar_result = await call_tool(
                            "get_sidebar_profiles", linkedin_username=uname
                        )
                        if isinstance(sidebar_result, dict):
                            for section_profiles in sidebar_result.get(
                                "sidebar_profiles", {}
                            ).values():
                                for path in section_profiles:
                                    slug = _slug_from_linkedin_url(path)
                                    if slug:
                                        sidebar_usernames.append(slug)
                    except Exception as se:
                        logger.debug(
                            "[bulk] sidebar expand failed for %s: %s", uname, se
                        )

                if sidebar_usernames:
                    new_sidebar = store.filter_unseen(sidebar_usernames)
                    logger.info(
                        "[bulk] Sidebar expansion found %d new leads from %d discovered",
                        len(new_sidebar), len(sidebar_usernames),
                    )
                    if new_sidebar:
                        store.update_job_progress(
                            job_id, total_leads_delta=len(new_sidebar)
                        )
                        sidebar_results = await scrape_people_batch(
                            new_sidebar,
                            sections=sections,
                            parse=parse,
                            search_term=f"{keywords}_sidebar",
                            save=save,
                            model=model,
                            job_id=job_id,
                            concurrent=concurrent,
                        )
                        total_scraped += len(
                            [r for r in sidebar_results if not r.get("skipped") and not r.get("error")]
                        )

        store.mark_query_done(query_id, result_count=len(usernames))
        query_count += 1

        # --- Anti-detection delay between queries ---
        delay = random.uniform(query_delay_min, query_delay_max)
        logger.info(
            "[bulk] Query done. Waiting %.1fs before next query "
            "(scraped=%d skipped=%d errors=%d store_total=%d)",
            delay, total_scraped, total_skipped, total_errors, store.seen_count(),
        )
        await asyncio.sleep(delay)

    store.finish_job(job_id)

    summary = {
        "job_id": job_id,
        "queries_processed": query_count,
        "total_scraped": total_scraped,
        "total_skipped": total_skipped,
        "total_errors": total_errors,
        "store_total": store.seen_count(),
        "output_folder": str(output_mgr.output_root()),
    }
    logger.info("[bulk] Job %s complete: %s", job_id, summary)
    return summary


# ---------------------------------------------------------------------------
# Retry failed leads (Issue 12)
# ---------------------------------------------------------------------------

async def retry_failed_leads(
    job_id: str,
    sections: str = _DEFAULT_PERSON_SECTIONS,
    parse: bool = True,
    save: bool = True,
    model: str | None = None,
    max_attempts: int = 3,
    delay_between_s: float = 5.0,
) -> dict[str, Any]:
    """Re-scrape all profiles that failed during a bulk job.

    Profiles are retried up to max_attempts times.  Each successful retry
    updates the lead record from 'error' → 'ok' in the store.

    Args:
        job_id:         The bulk job whose failures to retry.
        max_attempts:   Skip profiles that have already been attempted this
                        many times (prevents infinite retry loops).
        delay_between_s: Delay between retries (seconds).

    Returns:
        Summary dict: retried, succeeded, still_failed.
    """
    store = get_store()
    retried = 0
    succeeded = 0
    still_failed = 0

    while True:
        next_r = store.next_retry(job_id)
        if next_r is None:
            break
        retry_id, username, url, attempt = next_r

        if attempt > max_attempts:
            logger.warning(
                "[retry] Skipping %s — exceeded max_attempts=%d", username, max_attempts
            )
            store.mark_retry_done(retry_id, status="failed")
            still_failed += 1
            continue

        logger.info(
            "[retry] Attempt %d/%d for %s", attempt, max_attempts, username
        )
        retried += 1

        # Clear the 'error' status so scrape_person doesn't skip it as seen
        store._conn().execute(
            "DELETE FROM leads WHERE username = ? AND status = 'error'",
            (username,),
        )
        store._conn().commit()

        result = await scrape_person(
            username,
            sections=sections,
            parse=parse,
            search_term=None,
            save=save,
            model=model,
            job_id=job_id,
            _store=store,
        )

        if result.get("error"):
            # Re-enqueue with incremented attempt count
            store.mark_retry_done(retry_id, status="failed")
            store.enqueue_retry(
                job_id=job_id,
                username=username,
                url=url,
                error=result["error"],
                attempt=attempt + 1,
            )
            still_failed += 1
            logger.warning("[retry] Still failing: %s — %s", username, result["error"])
        else:
            store.mark_retry_done(retry_id, status="done")
            succeeded += 1
            logger.info("[retry] Succeeded: %s", username)

        if delay_between_s > 0:
            await asyncio.sleep(delay_between_s)

    summary = {
        "job_id": job_id,
        "retried": retried,
        "succeeded": succeeded,
        "still_failed": still_failed,
    }
    logger.info("[retry] Done: %s", summary)
    return summary


# ---------------------------------------------------------------------------
# Company scraping (unchanged)
# ---------------------------------------------------------------------------

async def scrape_company(
    company_name: str,
    sections: str | None = None,
    parse: bool = True,
    search_term: str | None = None,
    save: bool = True,
    model: str | None = None,
) -> dict[str, Any]:
    """Scrape a LinkedIn company page."""
    try:
        company_name = _company_from_input(company_name)
    except ValueError as e:
        logger.error("[company] Invalid input: %s", e)
        return {
            "company": company_name, "url": "", "raw": {}, "structured": {},
            "error": str(e),
        }
    logger.info("[company] Scraping: %s  sections=%s", company_name, sections)
    term = search_term or company_name
    try:
        kwargs: dict[str, Any] = {"company_name": company_name}
        if sections:
            kwargs["sections"] = sections

        result = await call_tool("get_company_profile", **kwargs)
        raw_sections: dict[str, str] = (
            result.get("sections", {}) if isinstance(result, dict) else {}
        )

        # ── OPTIMIZED PARSING: Use only structured parser ──
        structured: dict[str, Any] = {}
        if parse and raw_sections:
            try:
                structured = await llm_parser.parse_company(raw_sections, model=model)
            except Exception as parse_err:
                logger.warning("[company] %s — parse failed: %s", company_name, parse_err)

        posts_raw = raw_sections.pop("posts", None)
        jobs_raw = raw_sections.pop("jobs", None)

        record: dict[str, Any] = {
            "company": company_name,
            "url": result.get("url", f"https://www.linkedin.com/company/{company_name}/"),
            "raw": raw_sections,
            "structured": structured,
            "error": None,
        }

        if save:
            output_mgr.save_company_profile(term, record)
            if posts_raw:
                # Parse posts without raw preservation
                parsed_posts = await post_parser.parse_post(posts_raw, model=model, preserve_raw=False)
                output_mgr.save_posts(term, company_name, parsed_posts)
                record["posts_saved"] = True
                record["posts_count"] = len(parsed_posts)
            
            if jobs_raw:
                output_mgr.save_job(
                    term,
                    {
                        "company": company_name,
                        "job_id": f"{company_name}_jobs_listing",
                        "url": f"https://www.linkedin.com/company/{company_name}/jobs/",
                        "raw": {"jobs": jobs_raw},
                        "structured": {},
                        "error": None,
                    },
                )
                record["jobs_saved"] = True

        record["output_folder"] = output_mgr.output_root()
        return record

    except Exception as e:
        logger.error("[company] FAILED %s: %s", company_name, e, exc_info=True)
        return {
            "company": company_name,
            "url": f"https://www.linkedin.com/company/{company_name}/",
            "raw": {}, "structured": {}, "error": str(e),
        }


# ---------------------------------------------------------------------------
# Job scraping (unchanged)
# ---------------------------------------------------------------------------

async def search_jobs(
    keywords: str,
    location: str | None = None,
    max_pages: int = 2,
    date_posted: str | None = None,
    job_type: str | None = None,
    experience_level: str | None = None,
    work_type: str | None = None,
    easy_apply: bool = False,
    parse: bool = True,
    search_term: str | None = None,
    save: bool = True,
    model: str | None = None,
) -> dict[str, Any]:
    """Search LinkedIn jobs then scrape full details for each result."""
    logger.info("[jobs] keywords=%r location=%r max_pages=%d", keywords, location, max_pages)
    term = search_term or keywords

    kwargs: dict[str, Any] = {
        "keywords": keywords,
        "max_pages": max_pages,
        "easy_apply": easy_apply,
    }
    if location:
        kwargs["location"] = location
    if date_posted:
        kwargs["date_posted"] = date_posted
    if job_type:
        kwargs["job_type"] = job_type
    if experience_level:
        kwargs["experience_level"] = experience_level
    if work_type:
        kwargs["work_type"] = work_type

    search_result = await call_tool("search_jobs", **kwargs)

    job_ids: list[str] = []
    search_raw = ""
    section_errors: dict = {}
    if isinstance(search_result, dict):
        job_ids = search_result.get("job_ids", [])
        sections_data = search_result.get("sections", {})
        search_raw = "\n".join(sections_data.values()) if sections_data else ""
        section_errors = search_result.get("section_errors", {})
        if not job_ids:
            job_ids = _extract_job_ids_from_refs(search_result)

    logger.info("[jobs] Found %d job IDs", len(job_ids))

    if not job_ids:
        # Distinguish "search returned no results" from "search failed".
        # If section_errors is present, the search itself failed (network,
        # rate limit, etc.) — surface that so the caller knows.
        result = {
            "query": keywords,
            "location": location,
            "search_raw": search_raw,
            "jobs": [],
            "total_scraped": 0,
            "output_folder": str(output_mgr.output_root()),
        }
        if section_errors:
            result["section_errors"] = section_errors
            logger.warning(
                "[jobs] Search failed with errors: %s", list(section_errors.keys())
            )
        else:
            logger.info("[jobs] Search returned 0 results (no errors)")
        return result

    jobs = []
    for i, job_id in enumerate(job_ids):
        if i > 0:
            await asyncio.sleep(2.0)
        logger.info("[jobs] Scraping job %d/%d: %s", i + 1, len(job_ids), job_id)
        job = await scrape_job(
            job_id, parse=parse, search_term=term, save=False, model=model
        )
        jobs.append(job)

    if save and jobs:
        output_mgr.save_jobs_batch(term, jobs)

    return {
        "query": keywords, "location": location, "search_raw": search_raw,
        "jobs": jobs, "total_scraped": len(jobs),
        "output_folder": str(output_mgr.output_root()),
    }


async def scrape_job(
    job_id: str,
    parse: bool = True,
    search_term: str | None = None,
    save: bool = True,
    model: str | None = None,
) -> dict[str, Any]:
    """Scrape full details for a single job posting."""
    job_id = _job_id_from_input(job_id)
    logger.info("[job] Scraping job_id=%s", job_id)
    term = search_term or job_id
    try:
        result = await call_tool("get_job_details", job_id=job_id)
        raw_sections: dict[str, str] = (
            result.get("sections", {}) if isinstance(result, dict) else {}
        )
        raw_text = "\n".join(raw_sections.values())

        # ── PRESERVATION: Save raw data immediately ──
        preserver = get_preserver()
        
        # ── ENHANCED PARSING: Use new job parser ──
        enhanced_job: dict[str, Any] = {}
        if parse and raw_text:
            try:
                enhanced_job = await job_parser.parse_job(
                    raw_text,
                    model=model,
                    preserve_raw=True
                )
                logger.info(
                    "[job] %s — Enhanced parse complete",
                    job_id
                )
            except Exception as parse_err:
                from pipeline.token_tracker import BudgetExceededError
                if isinstance(parse_err, BudgetExceededError):
                    logger.warning(
                        "[job] %s — LLM budget cap hit",
                        job_id,
                    )
                else:
                    logger.warning("[job] %s — Enhanced parse failed: %s", job_id, parse_err)
        
        # ── LEGACY PARSING: Keep old parser for backward compatibility ──
        structured: dict[str, Any] = {}
        if parse and raw_text:
            try:
                structured = await llm_parser.parse_job(raw_text, model=model)
            except Exception as parse_err:
                logger.warning("[job] %s — Legacy parse failed: %s", job_id, parse_err)

        job_url = result.get("url", f"https://www.linkedin.com/jobs/view/{job_id}/")
        record: dict[str, Any] = {
            "job_id": job_id,
            "url": job_url,
            "raw": raw_sections,
            "structured": structured,
            "enhanced": enhanced_job,  # NEW: Enhanced job data
            "error": None,
        }

        if save:
            # Save with preservation layer
            preserver.save_with_preservation(
                data_id=job_id,
                raw_data=raw_sections,
                enhanced_data=enhanced_job,
                parse_status=enhanced_job.get("_parse_status", "success"),
                error=enhanced_job.get("_error"),
                data_type="job"
            )
            
            # Also save to output manager for backward compatibility
            output_mgr.save_job(term, record)

        record["output_folder"] = output_mgr.output_root()
        return record

    except Exception as e:
        logger.error("[job] FAILED %s: %s", job_id, e, exc_info=True)
        return {
            "job_id": job_id,
            "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
            "raw": {}, "structured": {}, "enhanced": {}, "error": str(e),
        }
