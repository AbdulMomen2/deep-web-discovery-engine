"""
Google Maps Scraper — FastAPI server  (v3 — scalable)
======================================================

Architecture
------------
  POST /scrape  →  drops job into asyncio.Queue
  _dispatcher   →  runs MAX_CONCURRENT workers simultaneously
  each worker   →  spawns worker.py as a subprocess (Playwright isolation)

This means:
  - Multiple /scrape requests never block each other
  - MAX_CONCURRENT limits how many browsers run at once (RAM/CPU guard)
  - Excess jobs queue up and are picked up automatically

Endpoints
---------
POST  /scrape            → 202  { job_id, status, queue_position }
GET   /jobs/{job_id}     → 200  { job_id, status, result_count?, results?, error? }
GET   /jobs              → 200  list of all jobs (summary, no results payload)
DELETE /jobs/{job_id}    → 204  remove a finished job from memory
GET   /health            → 200  { status, queued, running, done, error }
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

log = logging.getLogger("uvicorn.error")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
MAX_CONCURRENT = 3          # max simultaneous browser processes
JOB_TIMEOUT    = 600        # seconds before a running job is force-killed

_HERE       = os.path.dirname(os.path.abspath(__file__))
WORKER_PATH = os.path.join(_HERE, "worker.py")
PYTHON      = sys.executable

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
jobs:      dict[str, dict]  = {}   # job_id → job dict
job_queue: asyncio.Queue    = None  # type: ignore[assignment]  — set on startup

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="GMaps Scraper API", version="3.0.0")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
class ScrapeRequest(BaseModel):
    query:    str           = Field(..., description='e.g. "restaurants in Mirpur, Dhaka"')
    total:    Optional[int] = Field(None, description="Max results (None = all)")
    headless: bool          = Field(True,  description="Run browser invisibly")


class JobStatus(BaseModel):
    job_id:         str
    status:         str                    # queued | running | done | error
    queue_position: Optional[int]  = None  # only when status=queued
    result_count:   Optional[int]  = None
    results:        Optional[list] = None
    error:          Optional[str]  = None


class JobSummary(BaseModel):
    job_id:       str
    status:       str
    query:        str
    result_count: Optional[int] = None
    error:        Optional[str] = None


# ---------------------------------------------------------------------------
# Core worker coroutine
# ---------------------------------------------------------------------------
async def _run_worker(job_id: str, query: str, total: Optional[int], headless: bool):
    jobs[job_id]["status"] = "running"
    log.info("Job %s running — query=%r total=%s", job_id, query, total)

    cmd = [PYTHON, WORKER_PATH, query, str(total), str(headless)]

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=JOB_TIMEOUT
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            jobs[job_id].update({
                "status": "error",
                "result_count": 0,
                "results": None,
                "error": f"Job timed out after {JOB_TIMEOUT}s",
            })
            log.error("Job %s timed out", job_id)
            return

        # Forward worker logs (stderr) to uvicorn log
        if stderr_bytes:
            for line in stderr_bytes.decode(errors="replace").splitlines():
                if line.strip():
                    log.info("[worker %s] %s", job_id[:8], line)

        stdout_text = stdout_bytes.decode(errors="replace").strip()

        # Non-zero exit code
        if proc.returncode != 0:
            try:
                error_msg = json.loads(stdout_text).get("error", stdout_text)
            except Exception:
                error_msg = stdout_text or f"Worker exited with code {proc.returncode}"
            jobs[job_id].update({
                "status": "error", "result_count": 0,
                "results": None, "error": error_msg,
            })
            log.error("Job %s failed: %s", job_id, error_msg[:200])
            return

        # Parse JSON output
        try:
            results = json.loads(stdout_text)
        except json.JSONDecodeError as exc:
            jobs[job_id].update({
                "status": "error", "result_count": 0, "results": None,
                "error": f"Worker output not valid JSON: {exc} | raw: {stdout_text[:300]}",
            })
            log.error("Job %s JSON parse error — raw output: %s", job_id, stdout_text[:300])
            return

        jobs[job_id].update({
            "status": "done",
            "result_count": len(results),
            "results": results,
            "error": None,
        })
        log.info("Job %s done — %d results", job_id, len(results))

    except Exception as exc:
        log.exception("Job %s unexpected error", job_id)
        jobs[job_id].update({
            "status": "error", "result_count": 0,
            "results": None, "error": str(exc),
        })


# ---------------------------------------------------------------------------
# Dispatcher — runs MAX_CONCURRENT workers simultaneously
# ---------------------------------------------------------------------------
async def _dispatcher():
    semaphore = asyncio.Semaphore(MAX_CONCURRENT)

    async def _guarded(job_id, query, total, headless):
        async with semaphore:
            await _run_worker(job_id, query, total, headless)

    log.info("Dispatcher started (MAX_CONCURRENT=%d)", MAX_CONCURRENT)
    while True:
        job_id, query, total, headless = await job_queue.get()
        if jobs.get(job_id, {}).get("status") == "queued":
            asyncio.create_task(_guarded(job_id, query, total, headless))
        job_queue.task_done()


# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def startup():
    global job_queue
    job_queue = asyncio.Queue()
    asyncio.create_task(_dispatcher())
    log.info("GMaps Scraper API started")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    counts = {"queued": 0, "running": 0, "done": 0, "error": 0}
    for j in jobs.values():
        s = j.get("status", "unknown")
        counts[s] = counts.get(s, 0) + 1
    return {"status": "ok", **counts, "total_jobs": len(jobs)}


@app.post("/scrape", response_model=JobStatus, status_code=202)
async def start_scrape(req: ScrapeRequest):
    # Normalise: total=0 → None (unlimited)
    total = req.total if req.total and req.total > 0 else None

    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "status":       "queued",
        "query":        req.query,
        "total":        total,
        "headless":     req.headless,
        "result_count": None,
        "results":      None,
        "error":        None,
    }

    await job_queue.put((job_id, req.query, total, req.headless))

    # Calculate queue position (number of queued jobs ahead)
    queued_jobs   = [jid for jid, j in jobs.items() if j["status"] == "queued"]
    queue_position = queued_jobs.index(job_id) + 1

    log.info("Job %s queued (position %d) — query=%r total=%s",
             job_id, queue_position, req.query, total)

    return JobStatus(job_id=job_id, status="queued", queue_position=queue_position)


@app.get("/jobs", response_model=list[JobSummary])
def list_jobs():
    return [
        JobSummary(
            job_id=jid,
            status=j["status"],
            query=j.get("query", ""),
            result_count=j.get("result_count"),
            error=j.get("error"),
        )
        for jid, j in jobs.items()
    ]


@app.get("/jobs/{job_id}", response_model=JobStatus)
def get_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")

    queue_pos = None
    if job["status"] == "queued":
        queued = [jid for jid, j in jobs.items() if j["status"] == "queued"]
        queue_pos = queued.index(job_id) + 1 if job_id in queued else None

    return JobStatus(job_id=job_id, queue_position=queue_pos, **{
        k: job[k] for k in ("status", "result_count", "results", "error")
    })


@app.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    if job["status"] == "running":
        raise HTTPException(status_code=409, detail="Cannot delete a running job")
    del jobs[job_id]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=False)