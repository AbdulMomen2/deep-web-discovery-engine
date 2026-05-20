"""LinkedIn Lead Generation Pipeline API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

load_dotenv()

import pipeline.mcp_client as mcp
from pipeline.jobs import (
    scrape_person,
    scrape_people_batch,
    search_and_scrape,
    bulk_search_and_scrape,
    retry_failed_leads,
    scrape_company,
    search_jobs,
    scrape_job,
)
import pipeline.output_manager as output_mgr
from pipeline.token_tracker import tracker as token_tracker
from pipeline.lead_store import get_store
from pipeline.query_planner import QueryPlanner

# ---------------------------------------------------------------------------
# Logging: capture pipeline logs and stream them to the frontend via SSE
# ---------------------------------------------------------------------------

class _SSELogHandler(logging.Handler):
    """Forwards log records to an asyncio Queue for SSE streaming."""

    def __init__(self) -> None:
        super().__init__()
        self._queues: list[asyncio.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            try:
                self._queues.remove(q)
            except ValueError:
                pass

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        level = record.levelname
        with self._lock:
            dead = []
            for q in self._queues:
                try:
                    q.put_nowait({"level": level, "msg": msg})
                except asyncio.QueueFull:
                    dead.append(q)
            for q in dead:
                self._queues.remove(q)


_sse_handler = _SSELogHandler()
_sse_handler.setFormatter(logging.Formatter("%(name)s — %(message)s"))
_sse_handler.setLevel(logging.INFO)

# Attach to pipeline loggers
for _logger_name in ("pipeline.jobs", "pipeline.mcp_client", "pipeline.parser"):
    logging.getLogger(_logger_name).addHandler(_sse_handler)
    logging.getLogger(_logger_name).setLevel(logging.INFO)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Issue 14: API-level concurrency guard
# ---------------------------------------------------------------------------
# All MCP-bound scraping endpoints share this semaphore.  It limits how many
# requests can be in-flight to the MCP server simultaneously, preventing
# concurrent API calls from overwhelming the sequential tool queue.
#
# Set API_MCP_CONCURRENCY in .env to match your MCP worker account count.
# Default: 1 (fully sequential, safest for single-account setups).
# With N worker accounts: set to N.
_API_MCP_CONCURRENCY = int(os.environ.get("API_MCP_CONCURRENCY", "1"))
_mcp_semaphore: asyncio.Semaphore | None = None  # created in lifespan


def _get_mcp_sem() -> asyncio.Semaphore:
    global _mcp_semaphore
    if _mcp_semaphore is None:
        _mcp_semaphore = asyncio.Semaphore(_API_MCP_CONCURRENCY)
    return _mcp_semaphore


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Connecting to LinkedIn MCP server…")
    try:
        tools = await mcp.get_tools()
        logger.info("Ready — %d tools loaded", len(tools))
    except Exception as exc:
        logger.warning("MCP warm-up failed: %s", exc)
    yield
    await mcp.close()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="LinkedIn Lead Pipeline",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(_frontend_dir):
    app.mount("/static", StaticFiles(directory=_frontend_dir), name="static")


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class ScrapePersonRequest(BaseModel):
    username: str = Field(
        description="LinkedIn username slug OR full profile URL "
                    "(e.g. 'williamhgates' or 'https://www.linkedin.com/in/williamhgates/')"
    )
    sections: str = "experience,education,contact_info"
    parse: bool = True
    max_scrolls: int | None = None
    search_term: str | None = Field(default=None, description="Output folder name override")
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing (e.g. gpt-4o-mini)")


class ScrapePeopleRequest(BaseModel):
    usernames: list[str] = Field(
        description="List of username slugs or full LinkedIn profile URLs"
    )
    sections: str = "experience,education,contact_info"
    parse: bool = True
    delay_between_s: float = Field(default=3.0, description="Delay between profiles (sequential mode only)")
    search_term: str | None = Field(default=None, description="Output folder name override")
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing")
    concurrent: bool = Field(default=False, description="Scrape profiles in parallel (uses SCRAPE_CONCURRENCY workers)")


class SearchPeopleRequest(BaseModel):
    keywords: str
    location: str | None = None
    sections: str = "experience,education,contact_info"
    parse: bool = True
    max_results: int = Field(default=10, ge=1, description="No upper cap — LinkedIn returns ~10-50 per query regardless")
    delay_between_s: float = 4.0
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing")
    concurrent: bool = Field(default=False, description="Scrape profiles in parallel")


class ScrapeCompanyRequest(BaseModel):
    company_name: str = Field(
        description="Company slug OR full LinkedIn company URL "
                    "(e.g. 'anthropic' or 'https://www.linkedin.com/company/anthropic/')"
    )
    sections: str | None = None
    parse: bool = True
    search_term: str | None = Field(default=None, description="Output folder name override")
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing")


class SearchJobsRequest(BaseModel):
    keywords: str
    location: str | None = None
    max_pages: int = Field(default=2, ge=1, le=10)
    date_posted: str | None = None
    job_type: str | None = None
    experience_level: str | None = None
    work_type: str | None = None
    easy_apply: bool = False
    parse: bool = True
    search_term: str | None = Field(default=None, description="Output folder name override")
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing")


class ScrapeJobRequest(BaseModel):
    job_id: str = Field(
        description="LinkedIn job ID or full job URL "
                    "(e.g. '4252026496' or 'https://www.linkedin.com/jobs/view/4252026496/')"
    )
    parse: bool = True
    search_term: str | None = Field(default=None, description="Output folder name override")
    save: bool = Field(default=True, description="Persist JSON + CSV to output folder")
    model: str | None = Field(default=None, description="OpenAI model for parsing")


# ---------------------------------------------------------------------------
# Bulk / scale request models
# ---------------------------------------------------------------------------

class BulkSearchRequest(BaseModel):
    """Drive thousands of queries to collect 100k+ leads."""
    queries: list[dict] | None = Field(
        default=None,
        description="Pre-planned query list from QueryPlanner. "
                    "Each item: {keywords, location?}. "
                    "Mutually exclusive with base_keywords+region."
    )
    # Convenience: auto-plan from a base keyword + region
    base_keywords: str | None = Field(
        default=None,
        description="Base role/skill string, e.g. 'software engineer'. "
                    "Used with region to auto-generate queries."
    )
    region: str | None = Field(
        default=None,
        description="Named location preset. One of: us_major_cities, us_tech_hubs, "
                    "uk_cities, eu_major_cities, apac_cities, global_top50."
    )
    seniority_levels: list[str] | None = Field(
        default=None,
        description="Seniority prefixes, e.g. ['senior', 'lead', 'staff']. "
                    "Combined with base_keywords to expand queries."
    )
    extra_keyword_variants: list[str] | None = Field(
        default=None,
        description="Additional full keyword strings to include."
    )
    max_queries: int = Field(
        default=500, ge=1,
        description="Max number of search queries to generate/run."
    )
    sections: str = "experience,education,contact_info"
    parse: bool = True
    save: bool = True
    model: str | None = None
    job_id: str | None = Field(
        default=None,
        description="Resume an existing bulk job by ID. "
                    "If provided, queries/base_keywords/region are ignored."
    )
    concurrent: bool = Field(
        default=True,
        description="Scrape profiles in parallel (recommended with multiple MCP workers)."
    )
    sidebar_expand: bool = Field(
        default=False,
        description="Expand each profile's sidebar to discover additional leads. "
                    "Increases coverage but adds more requests per profile."
    )
    target_leads: int | None = Field(
        default=None,
        description="Stop early once this many new leads have been collected."
    )
    query_delay_min: float = Field(
        default=8.0,
        description="Minimum seconds between search queries (anti-detection)."
    )
    query_delay_max: float = Field(
        default=18.0,
        description="Maximum seconds between search queries (anti-detection)."
    )


class QueryPlanRequest(BaseModel):
    """Preview the query plan without running it."""
    base_keywords: str
    region: str | None = None
    locations: list[str] | None = None
    seniority_levels: list[str] | None = None
    extra_keyword_variants: list[str] | None = None
    max_queries: int = Field(default=500, ge=1)
    results_per_query: int = Field(default=10, description="Estimated results per query for lead count estimate")


# ---------------------------------------------------------------------------
# Token usage helper
# ---------------------------------------------------------------------------

def _with_tokens(data: dict[str, Any]) -> dict[str, Any]:
    """Attach the current session token usage summary to a response dict."""
    s = token_tracker.summary()
    data["token_usage"] = {
        "input_tokens":  s.total_input_tokens,
        "output_tokens": s.total_output_tokens,
        "total_tokens":  s.total_tokens,
        "cost_usd":      s.total_cost_usd,
    }
    return data


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def root():
    index = os.path.join(_frontend_dir, "index.html")
    if os.path.isfile(index):
        return FileResponse(index)
    return {"message": "LinkedIn Lead Pipeline — see /docs"}


@app.get("/health")
async def health():
    mcp_ok = False
    mcp_error = None
    conn_info: dict = {}
    try:
        tools = await mcp.get_tools()
        mcp_ok = len(tools) > 0
        conn_info = mcp.connection_info()
    except Exception as exc:
        cause = exc
        if hasattr(exc, "exceptions") and exc.exceptions:
            cause = exc.exceptions[0]
        mcp_error = str(cause)
        conn_info = mcp.connection_info()

    # Issue 16: document known-broken tools so callers aren't surprised
    broken_tools = [
        {
            "name": "connect_with_person",
            "status": "broken",
            "issue": "https://github.com/stickerdaniel/linkedin-mcp-server/issues/365",
            "note": "Connection request flow broken — do not use in automated pipelines.",
        },
        {
            "name": "get_conversation",
            "status": "broken",
            "issue": "https://github.com/stickerdaniel/linkedin-mcp-server/issues/307",
            "note": "Conversation reading broken — use get_inbox + manual follow-up.",
        },
    ]

    return {
        "status": "ok",
        "mcp": {
            "connected": mcp_ok,
            "error": mcp_error,
            **conn_info,
        },
        "api_mcp_concurrency": _API_MCP_CONCURRENCY,
        "broken_tools": broken_tools,
    }


@app.get("/tools")
async def list_tools():
    try:
        tools = await mcp.get_tools()
        return {"tools": [{"name": n} for n in tools]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/logs/stream")
async def stream_logs():
    """SSE endpoint — streams pipeline log lines to the browser in real time."""
    q = _sse_handler.subscribe()

    async def generator():
        try:
            while True:
                try:
                    record = await asyncio.wait_for(q.get(), timeout=30.0)
                    yield {"event": "log", "data": json.dumps(record)}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": ""}
        except asyncio.CancelledError:
            pass
        finally:
            _sse_handler.unsubscribe(q)

    return EventSourceResponse(generator())


# ── Person endpoints ──────────────────────────────────────────────────────────

@app.post("/scrape/person")
async def api_scrape_person(req: ScrapePersonRequest):
    async with _get_mcp_sem():
        result = await scrape_person(
            req.username, sections=req.sections,
            parse=req.parse, max_scrolls=req.max_scrolls,
            search_term=req.search_term, save=req.save, model=req.model,
        )
    return _with_tokens(result)


@app.post("/scrape/people")
async def api_scrape_people(req: ScrapePeopleRequest):
    async with _get_mcp_sem():
        results = await scrape_people_batch(
            req.usernames, sections=req.sections,
            parse=req.parse, delay_between_s=req.delay_between_s,
            search_term=req.search_term, save=req.save, model=req.model,
            concurrent=req.concurrent,
        )
    return _with_tokens({"total": len(results), "results": results})


@app.post("/scrape/search-people")
async def api_search_and_scrape(req: SearchPeopleRequest):
    async with _get_mcp_sem():
        result = await search_and_scrape(
            req.keywords, location=req.location, sections=req.sections,
            parse=req.parse, max_results=req.max_results,
            delay_between_s=req.delay_between_s, save=req.save, model=req.model,
            concurrent=req.concurrent,
        )
    return _with_tokens(result)


# ── Company endpoints ─────────────────────────────────────────────────────────

@app.post("/scrape/company")
async def api_scrape_company(req: ScrapeCompanyRequest):
    async with _get_mcp_sem():
        result = await scrape_company(
            req.company_name, sections=req.sections, parse=req.parse,
            search_term=req.search_term, save=req.save, model=req.model,
        )
    return _with_tokens(result)


# ── Job endpoints ─────────────────────────────────────────────────────────────

@app.post("/scrape/jobs")
async def api_search_jobs(req: SearchJobsRequest):
    async with _get_mcp_sem():
        result = await search_jobs(
            req.keywords, location=req.location, max_pages=req.max_pages,
            date_posted=req.date_posted, job_type=req.job_type,
            experience_level=req.experience_level, work_type=req.work_type,
            easy_apply=req.easy_apply, parse=req.parse,
            search_term=req.search_term, save=req.save, model=req.model,
        )
    return _with_tokens(result)


@app.post("/scrape/job")
async def api_scrape_job(req: ScrapeJobRequest):
    async with _get_mcp_sem():
        result = await scrape_job(
            req.job_id, parse=req.parse,
            search_term=req.search_term, save=req.save, model=req.model,
        )
    return _with_tokens(result)


# ── Bulk / scale endpoints ────────────────────────────────────────────────────

@app.post("/scrape/bulk")
async def api_bulk_search(req: BulkSearchRequest):
    """Launch or resume a bulk lead generation job.

    Two modes:
    - Resume: pass job_id to continue a previously started job.
    - New: pass queries list OR base_keywords+region to auto-plan.
    """
    planner = QueryPlanner()

    if req.job_id:
        queries: list[dict] = []  # loaded from DB in bulk_search_and_scrape
    elif req.queries:
        queries = req.queries
    elif req.base_keywords and req.region:
        queries = planner.plan_region(
            base_keywords=req.base_keywords,
            region=req.region,
            seniority_levels=req.seniority_levels,
            extra_keyword_variants=req.extra_keyword_variants,
            max_queries=req.max_queries,
        )
    elif req.base_keywords:
        queries = planner.plan(
            base_keywords=req.base_keywords,
            seniority_levels=req.seniority_levels,
            extra_keyword_variants=req.extra_keyword_variants,
            max_queries=req.max_queries,
        )
    else:
        raise HTTPException(
            status_code=422,
            detail="Provide job_id (resume), queries list, or base_keywords+region.",
        )

    # Bulk jobs manage their own internal pacing — no semaphore needed here
    result = await bulk_search_and_scrape(
        queries=queries,
        sections=req.sections,
        parse=req.parse,
        save=req.save,
        model=req.model,
        job_id=req.job_id,
        concurrent=req.concurrent,
        sidebar_expand=req.sidebar_expand,
        target_leads=req.target_leads,
        query_delay_min=req.query_delay_min,
        query_delay_max=req.query_delay_max,
    )
    return _with_tokens(result)


@app.get("/scrape/bulk/{job_id}/status")
async def api_bulk_status(job_id: str):
    """Get the current status, progress, ETA, and failure summary of a bulk job.

    Response includes:
      - status: running | done | paused
      - pct_complete: 0–100
      - eta_seconds / eta_human: estimated time remaining
      - done_leads / failed_leads / retry_pending
      - pending_queries / done_queries / total_queries
    """
    store = get_store()
    status = store.job_status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    return status


@app.post("/scrape/bulk/{job_id}/pause")
async def api_bulk_pause(job_id: str):
    """Pause a running bulk job.

    The job will stop after the current query completes.
    Resume with POST /scrape/bulk/{job_id}/resume.
    """
    store = get_store()
    ok = store.pause_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    return {"job_id": job_id, "status": "paused"}


@app.post("/scrape/bulk/{job_id}/resume")
async def api_bulk_resume_pause(job_id: str):
    """Resume a paused bulk job.

    Note: this only clears the paused flag in the DB.  The job loop must be
    re-triggered by calling POST /scrape/bulk with the same job_id.
    """
    store = get_store()
    ok = store.resume_job_pause(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    return {"job_id": job_id, "status": "running", "note": "Call POST /scrape/bulk with job_id to restart the loop."}


@app.get("/scrape/bulk/jobs/list")
async def api_bulk_list_jobs(limit: int = 20):
    """List recent bulk jobs with progress and ETA."""
    store = get_store()
    return {"jobs": store.list_jobs(limit=limit)}


@app.get("/scrape/bulk/{job_id}/failures")
async def api_bulk_failures(job_id: str):
    """List profiles that failed during a bulk job."""
    store = get_store()
    failures = store.failed_leads(job_id)
    retry_stats = store.retry_queue_stats(job_id)
    return {
        "job_id": job_id,
        "failed_count": len(failures),
        "retry_stats": retry_stats,
        "failures": failures,
    }


class RetryRequest(BaseModel):
    max_attempts: int = Field(default=3, ge=1, le=10)
    sections: str = "experience,education,contact_info"
    parse: bool = True
    save: bool = True
    model: str | None = None
    delay_between_s: float = Field(default=5.0, description="Delay between retries (seconds)")


@app.post("/scrape/bulk/{job_id}/retry")
async def api_bulk_retry(job_id: str, req: RetryRequest):
    """Retry all failed profiles from a bulk job.

    Profiles are re-scraped up to max_attempts times.
    Already-succeeded profiles are not re-scraped.
    """
    store = get_store()
    if store.job_status(job_id) is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")

    async with _get_mcp_sem():
        result = await retry_failed_leads(
            job_id=job_id,
            sections=req.sections,
            parse=req.parse,
            save=req.save,
            model=req.model,
            max_attempts=req.max_attempts,
            delay_between_s=req.delay_between_s,
        )
    return _with_tokens(result)


@app.get("/query-plan/preview")
async def api_query_plan_preview(
    base_keywords: str,
    region: str | None = None,
    max_queries: int = 500,
    results_per_query: int = 10,
):
    """Preview the query plan and lead estimate without running anything."""
    planner = QueryPlanner()
    if region:
        queries = planner.plan_region(
            base_keywords=base_keywords,
            region=region,
            max_queries=max_queries,
        )
    else:
        queries = planner.plan(
            base_keywords=base_keywords,
            max_queries=max_queries,
        )
    return {
        "query_count": len(queries),
        "estimated_leads_before_dedup": len(queries) * results_per_query,
        "results_per_query_assumption": results_per_query,
        "sample_queries": queries[:10],
        "available_regions": QueryPlanner.available_regions(),
    }


@app.get("/query-plan/regions")
async def api_list_regions():
    """List available location region presets and their cities."""
    return {
        r: QueryPlanner.region_cities(r)
        for r in QueryPlanner.available_regions()
    }


# ── Store / dedup stats ───────────────────────────────────────────────────────

@app.get("/store/stats")
async def api_store_stats():
    """Return deduplication store statistics."""
    store = get_store()
    return {
        "total_seen": store.seen_count(),
        "db_path": store._db_path,
    }


# ── Output browsing ───────────────────────────────────────────────────────────

@app.get("/output/list")
async def list_output():
    """List all saved output folders and their category sub-folders."""
    root = output_mgr.output_root()
    if not os.path.isdir(root):
        return {"output_root": root, "searches": []}

    searches = []
    for search_dir in sorted(os.listdir(root)):
        search_path = os.path.join(root, search_dir)
        if not os.path.isdir(search_path):
            continue
        categories: dict[str, list[str]] = {}
        for cat_dir in sorted(os.listdir(search_path)):
            cat_path = os.path.join(search_path, cat_dir)
            if os.path.isdir(cat_path):
                categories[cat_dir] = sorted(os.listdir(cat_path))
        searches.append({"name": search_dir, "categories": categories})

    return {"output_root": root, "searches": searches}


@app.get("/output/download")
async def download_output_file(path: str):
    """Download a specific output file by relative path under the output root.

    Example: /output/download?path=anthropic/company_profile/anthropic.csv
    """
    root = output_mgr.output_root()
    # Security: resolve and ensure the path stays inside output root
    full_path = os.path.realpath(os.path.join(root, path))
    if not full_path.startswith(os.path.realpath(root)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not os.path.isfile(full_path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(full_path, filename=os.path.basename(full_path))


# ── Token usage ───────────────────────────────────────────────────────────────

@app.get("/tokens/usage")
async def get_token_usage():
    """Return accumulated token usage, cost, and budget status for this session."""
    s = token_tracker.summary()
    return {
        "total_input_tokens":  s.total_input_tokens,
        "total_output_tokens": s.total_output_tokens,
        "total_tokens":        s.total_tokens,
        "total_cost_usd":      s.total_cost_usd,
        "budget_usd":          s.budget_usd,
        "alert_usd":           s.alert_usd,
        "budget_remaining_usd": s.budget_remaining_usd,
        "budget_status": (
            "exceeded" if s.budget_usd is not None and s.total_cost_usd >= s.budget_usd
            else "warning" if s.alert_usd is not None and s.total_cost_usd >= s.alert_usd
            else "ok"
        ),
        "by_model":            s.by_model,
        "calls":               s.calls,
    }


@app.post("/tokens/reset")
async def reset_token_usage():
    """Reset the session token counter."""
    token_tracker.reset()
    return {"status": "reset"}


@app.get("/tokens/pricing")
async def get_pricing():
    """Return the pricing table used for cost estimation."""
    return token_tracker.pricing_table()


# ── Export ────────────────────────────────────────────────────────────────────

@app.get("/export/csv")
async def export_csv(
    search_term: str | None = None,
    company: str | None = None,
    location: str | None = None,
):
    """Stream all person leads as CSV directly from the database.

    Replaces the old in-memory _last_results approach — safe at any scale.
    Optional filters: search_term, company (partial match), location (partial match).

    Example: /export/csv?search_term=software+engineer&location=New+York
    """
    def _generate():
        for chunk in output_mgr.export_leads_csv(
            search_term=search_term,
            company_filter=company,
            location_filter=location,
        ):
            yield chunk

    return StreamingResponse(
        _generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=leads.csv"},
    )


@app.get("/export/jobs/csv")
async def export_jobs_csv(search_term: str | None = None):
    """Stream all jobs as CSV directly from the database."""
    def _generate():
        for chunk in output_mgr.export_jobs_csv(search_term=search_term):
            yield chunk

    return StreamingResponse(
        _generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=jobs.csv"},
    )


@app.get("/leads")
async def query_leads(
    search_term: str | None = None,
    company: str | None = None,
    location: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """Query person leads from the database with optional filters.

    Returns paginated JSON results.
    Example: /leads?company=Google&location=New+York&limit=50
    """
    results = output_mgr.query_leads(
        search_term=search_term,
        company=company,
        location=location,
        limit=min(limit, 1000),
        offset=offset,
    )
    stats = output_mgr.db_stats()
    return {
        "total_in_db": stats["total_persons"],
        "returned": len(results),
        "offset": offset,
        "limit": limit,
        "results": results,
    }


@app.get("/db/stats")
async def db_stats():
    """Return row counts for all database tables."""
    return output_mgr.db_stats()
