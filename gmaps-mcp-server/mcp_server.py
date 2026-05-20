"""
Google Maps Scraper — MCP Server
==================================
Bridges FastMCP ↔ the FastAPI scraper server.

Tools exposed
-------------
scrape_google_maps   Search Google Maps; returns a JSON array of businesses.
list_jobs            List recent job IDs and their statuses.
get_job_results      Fetch results for a specific job_id directly.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
from fastmcp import FastMCP

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
API_BASE        = "http://localhost:8000"
POLL_INTERVAL   = 3          # seconds between status checks
JOB_TIMEOUT     = 300        # seconds before we give up waiting
HTTP_TIMEOUT    = 30.0       # seconds for individual HTTP requests

# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------
mcp = FastMCP("gmaps-scraper")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
async def _post_scrape(client: httpx.AsyncClient, query: str,
                       total: int | None, headless: bool) -> str:
    """Submit a scrape job and return the job_id."""
    payload = {"query": query, "total": total, "headless": headless}
    r = await client.post(f"{API_BASE}/scrape", json=payload)
    r.raise_for_status()
    return r.json()["job_id"]


async def _poll_until_done(client: httpx.AsyncClient, job_id: str) -> dict:
    """Poll GET /jobs/{job_id} until status is 'done' or 'error'."""
    elapsed = 0
    while elapsed < JOB_TIMEOUT:
        await asyncio.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL

        r = await client.get(f"{API_BASE}/jobs/{job_id}")
        r.raise_for_status()
        data = r.json()

        status = data.get("status")
        if status == "done":
            return data
        if status == "error":
            raise RuntimeError(f"Scrape job failed on server: {data.get('error')}")
        # still "running" — keep polling

    raise TimeoutError(
        f"Job {job_id} did not finish within {JOB_TIMEOUT}s. "
        "Try GET /jobs/{job_id} later or increase JOB_TIMEOUT."
    )


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
@mcp.tool()
async def scrape_google_maps(
    query: str,
    total: int | None = None,
    headless: bool = True,
) -> str:
    """
    Search Google Maps and return business listings as a JSON array.

    Each item contains: name, business_type, address, phone_number, website,
    domain, hours, plus_code, latitude, longitude, reviews_count,
    reviews_average, search_query, category, location.

    Args:
        query:    Search term, e.g. "restaurants in Mirpur, Dhaka"
        total:    Maximum number of results (omit for all available)
        headless: Run the browser invisibly (default: True)

    Returns:
        JSON string — array of business objects, or an error message.
    """
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            job_id = await _post_scrape(client, query, total, headless)
            log.info("Submitted job %s for query %r", job_id, query)

            result = await _poll_until_done(client, job_id)

        businesses = result.get("results") or []
        return json.dumps(
            {
                "job_id":       result.get("job_id", job_id),
                "result_count": len(businesses),
                "results":      businesses,
            },
            ensure_ascii=False,
            indent=2,
        )

    except httpx.ConnectError:
        return json.dumps({
            "error": f"Cannot connect to the scraper API at {API_BASE}. "
                     "Make sure the FastAPI server is running."
        })
    except httpx.HTTPStatusError as exc:
        return json.dumps({
            "error": f"API returned HTTP {exc.response.status_code}: {exc.response.text}"
        })
    except TimeoutError as exc:
        return json.dumps({"error": str(exc)})
    except Exception as exc:
        log.exception("Unexpected error in scrape_google_maps")
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
async def get_job_results(job_id: str) -> str:
    """
    Retrieve the results of a previously submitted scrape job.

    Useful when a job is still running or you want to re-fetch results
    without re-scraping.

    Args:
        job_id: The UUID returned by scrape_google_maps (visible in its output)

    Returns:
        JSON string with status and results (or error).
    """
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get(f"{API_BASE}/jobs/{job_id}")
            if r.status_code == 404:
                return json.dumps({"error": f"Job '{job_id}' not found."})
            r.raise_for_status()
            return json.dumps(r.json(), ensure_ascii=False, indent=2)
    except httpx.ConnectError:
        return json.dumps({"error": f"Cannot connect to {API_BASE}."})
    except Exception as exc:
        return json.dumps({"error": str(exc)})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run()