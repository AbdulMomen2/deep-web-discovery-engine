"""Worker pool: manages N LinkedIn account workers and dispatches tool calls.

Architecture
------------
                ┌─────────────────────────────────────────┐
                │              WorkerPool                  │
                │                                          │
                │  Worker-0  (account-0, browser-0)        │
                │  Worker-1  (account-1, browser-1)        │
                │  Worker-N  (account-N, browser-N)        │
                │                                          │
                │  asyncio.Queue  ← pending tool calls     │
                └─────────────────────────────────────────┘

Each worker owns:
  - One LinkedIn account (its own cookies.json / profile dir)
  - One Patchright browser instance
  - Its own MouseState (no shared DOM writes)

Tool calls are dispatched to the first available worker.  If all workers are
busy the call waits in a queue.  This replaces the old single-browser
singleton + SequentialToolExecutionMiddleware pattern.

Account layout on disk
----------------------
The pool expects accounts to be laid out under a configurable root:

    <accounts_root>/
        account-0/
            profile/          ← browser profile dir
            cookies.json      ← portable auth cookies
        account-1/
            profile/
            cookies.json
        ...

The number of workers is inferred from how many ``account-N`` directories
exist under ``accounts_root``.  A single-account setup (the original layout)
is supported by setting ``accounts_root`` to the parent of the existing
``~/.linkedin-mcp`` directory and having only ``account-0``.

Environment variables
---------------------
LINKEDIN_ACCOUNTS_ROOT   Path to the accounts root directory.
                         Default: ~/.linkedin-mcp/accounts
LINKEDIN_WORKER_COUNT    Override the number of workers (useful for testing).
                         Default: auto-detect from directory count.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from linkedin_mcp_server.config import get_config
from linkedin_mcp_server.timing import TimingProfile, resolve_profile
from linkedin_mcp_server.worker import Worker, WorkerStatus

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_ACCOUNTS_ROOT = Path.home() / ".linkedin-mcp" / "accounts"
_ACCOUNT_DIR_PREFIX = "account-"

# Default timeout (seconds) for pool.acquire() — how long a caller will wait
# for a free worker before raising asyncio.TimeoutError.
# Covers the worst case: all N workers are in rate-limit cooldown simultaneously.
# Override via LINKEDIN_POOL_ACQUIRE_TIMEOUT_S env var.
_DEFAULT_ACQUIRE_TIMEOUT_S: float = float(
    os.environ.get("LINKEDIN_POOL_ACQUIRE_TIMEOUT_S", "120")
)


# ---------------------------------------------------------------------------
# Pool
# ---------------------------------------------------------------------------

class WorkerPool:
    """Manages a pool of LinkedIn scraping workers.

    Usage::

        pool = WorkerPool()
        await pool.start()

        async with pool.acquire() as worker:
            extractor = worker.make_extractor()
            result = await extractor.scrape_person(...)

        await pool.close()

    The pool is also available as a process-level singleton via
    ``get_pool()`` / ``close_pool()``.
    """

    def __init__(
        self,
        accounts_root: Path | None = None,
        *,
        worker_count_override: int | None = None,
        timing_profile: TimingProfile | str | None = None,
    ) -> None:
        self._accounts_root = accounts_root or _resolve_accounts_root()
        self._workers: list[Worker] = []
        self._available: asyncio.Queue[Worker] = asyncio.Queue()
        self._started = False
        self._worker_count_override = worker_count_override
        self._timing_profile = resolve_profile(timing_profile)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Discover account directories and start all workers."""
        if self._started:
            return

        account_dirs = _discover_account_dirs(
            self._accounts_root, self._worker_count_override
        )
        if not account_dirs:
            raise RuntimeError(
                f"No account directories found under {self._accounts_root}. "
                f"Expected at least one '{_ACCOUNT_DIR_PREFIX}0' directory with "
                f"a 'profile/' subdirectory and 'cookies.json'."
            )

        config = get_config()
        viewport = {
            "width": config.browser.viewport_width,
            "height": config.browser.viewport_height,
        }

        start_tasks = []
        for idx, account_dir in enumerate(account_dirs):
            worker = Worker(
                worker_id=idx,
                profile_dir=account_dir / "profile",
                cookie_path=account_dir / "cookies.json",
                timing=self._timing_profile,
            )
            self._workers.append(worker)
            start_tasks.append(
                _start_worker(
                    worker,
                    headless=config.browser.headless,
                    user_agent=config.browser.user_agent,
                    viewport=viewport,
                    slow_mo=config.browser.slow_mo,
                    chrome_path=config.browser.chrome_path,
                    proxy=config.browser.proxy,
                )
            )

        # Start all workers concurrently — faster than sequential startup
        results = await asyncio.gather(*start_tasks, return_exceptions=True)

        started_count = 0
        for worker, result in zip(self._workers, results):
            if isinstance(result, Exception):
                logger.error(
                    "Worker %d failed to start: %s", worker.worker_id, result
                )
                worker.status = WorkerStatus.FAILED
            else:
                await self._available.put(worker)
                started_count += 1

        if started_count == 0:
            raise RuntimeError(
                "All workers failed to start. Check account credentials and "
                "run --login for each account slot."
            )

        self._started = True
        logger.info(
            "WorkerPool started: %d/%d workers ready",
            started_count,
            len(self._workers),
        )
        # Refresh staleness for all slots on startup
        try:
            from linkedin_mcp_server.account_registry import get_registry
            get_registry().refresh_staleness()
        except Exception as exc:
            logger.debug("Registry staleness refresh failed (ignored): %s", exc)

    async def close(self) -> None:
        """Close all workers and release resources."""
        self._started = False
        close_tasks = [w.close() for w in self._workers]
        await asyncio.gather(*close_tasks, return_exceptions=True)
        self._workers.clear()
        # Drain the queue
        while not self._available.empty():
            try:
                self._available.get_nowait()
            except asyncio.QueueEmpty:
                break
        logger.info("WorkerPool closed")

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    @asynccontextmanager
    async def acquire(self, *, timeout: float | None = _DEFAULT_ACQUIRE_TIMEOUT_S) -> AsyncIterator[Worker]:
        """Acquire a free worker, use it, then return it to the pool.

        Waits until a worker is available.  Raises ``asyncio.TimeoutError``
        if *timeout* seconds elapse before a worker becomes free.

        The default timeout is ``_DEFAULT_ACQUIRE_TIMEOUT_S`` (120 s), read
        from ``LINKEDIN_POOL_ACQUIRE_TIMEOUT_S`` env var.  Pass ``timeout=None``
        to wait indefinitely (not recommended — all workers could be stuck).

        The worker is automatically released (and marked idle or failed)
        when the context manager exits, even if an exception is raised.

        Rate-limit handling
        -------------------
        Before yielding the worker, ``wait_for_budget()`` is called to enforce
        proactive throttling.  If a ``RateLimitError`` is raised during the
        tool call, the worker enters cooldown and is not returned to the pool
        until the cooldown expires.

        Example::

            async with pool.acquire() as worker:
                result = await worker.make_extractor().scrape_person(...)
        """
        if not self._started:
            raise RuntimeError("WorkerPool has not been started. Call await pool.start() first.")

        wait_start = time.monotonic()
        try:
            worker = await asyncio.wait_for(self._available.get(), timeout=timeout)
        except asyncio.TimeoutError:
            available = self._available.qsize()
            statuses = [w.status for w in self._workers]
            raise asyncio.TimeoutError(
                f"No worker became available within {timeout}s. "
                f"Pool size: {len(self._workers)}, queue depth: {available}, "
                f"worker statuses: {statuses}. "
                "Consider increasing LINKEDIN_POOL_ACQUIRE_TIMEOUT_S or adding more accounts."
            ) from None
        wait_s = time.monotonic() - wait_start
        if wait_s > 1.0:
            logger.debug("Waited %.2fs for a free worker", wait_s)

        # Enforce rate budget before yielding
        await worker.wait_for_budget()

        worker.acquire()
        success = False
        rate_limited = False
        try:
            yield worker
            success = True
        except Exception as exc:
            # Import here to avoid circular dependency at module load
            from linkedin_mcp_server.core.exceptions import RateLimitError
            if isinstance(exc, RateLimitError):
                worker.handle_rate_limit_error(exc)
                rate_limited = True
            raise
        finally:
            worker.release(success=success, rate_limited=rate_limited)
            # Update the account registry with health outcome
            try:
                from linkedin_mcp_server.account_registry import get_registry
                registry = get_registry()
                if success:
                    registry.record_healthy(worker.worker_id)
                    # Export updated cookies back to disk so the on-disk
                    # cookies.json stays fresh.  LinkedIn may rotate li_at
                    # during a session; stale on-disk cookies cause auth
                    # failures on the next server restart (issue #31).
                    asyncio.create_task(
                        _export_worker_cookies(worker, registry),
                        name=f"cookie-export-worker-{worker.worker_id}",
                    )
                elif not rate_limited:
                    registry.record_failure(worker.worker_id)
            except Exception as reg_exc:
                logger.debug("Registry update failed (ignored): %s", reg_exc)

            if worker.status == WorkerStatus.FAILED:
                asyncio.create_task(
                    self._restart_worker(worker),
                    name=f"restart-worker-{worker.worker_id}",
                )
            elif worker.status == WorkerStatus.COOLING:
                asyncio.create_task(
                    self._return_after_cooldown(worker),
                    name=f"cooldown-worker-{worker.worker_id}",
                )
            elif worker.status == WorkerStatus.IDLE:
                await self._available.put(worker)

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    @property
    def size(self) -> int:
        """Total number of workers (including failed ones)."""
        return len(self._workers)

    @property
    def available_count(self) -> int:
        """Number of workers currently idle and ready."""
        return self._available.qsize()

    def status_summary(self) -> list[dict]:
        """Return a list of per-worker status dicts for diagnostics."""
        return [
            {
                "worker_id": w.worker_id,
                "status": w.status,
                "timing": w.timing.value,
                "request_count": w.request_count,
                "error_count": w.error_count,
                "last_used_ago_s": round(time.monotonic() - w.last_used_at, 1),
                "budget": w.budget.status(),
            }
            for w in self._workers
        ]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _restart_worker(self, worker: Worker) -> None:
        """Close and re-start a failed worker, then return it to the pool.

        The worker's RateLimitBudget is intentionally preserved across restarts
        so that cooldown timers and hourly request history survive the browser
        restart.  Only the browser process and error counter are reset.
        """
        logger.warning("Restarting failed worker %d", worker.worker_id)
        try:
            await worker.close()
        except Exception as exc:
            logger.warning("Error closing worker %d during restart: %s", worker.worker_id, exc)

        # Reset the consecutive error counter so the worker doesn't immediately
        # fail again on its first post-restart error.  The budget (cooldown,
        # request history) is preserved — it lives on the Worker instance and
        # __post_init__ is not called again.
        worker.error_count = 0

        config = get_config()
        try:
            await _start_worker(
                worker,
                headless=config.browser.headless,
                user_agent=config.browser.user_agent,
                viewport={
                    "width": config.browser.viewport_width,
                    "height": config.browser.viewport_height,
                },
                slow_mo=config.browser.slow_mo,
                chrome_path=config.browser.chrome_path,
                proxy=config.browser.proxy,
            )
            await self._available.put(worker)
            logger.info("Worker %d restarted successfully", worker.worker_id)
        except Exception as exc:
            logger.error("Worker %d restart failed: %s", worker.worker_id, exc)
            worker.status = WorkerStatus.FAILED

    async def _return_after_cooldown(self, worker: Worker) -> None:
        """Wait out the rate-limit cooldown then return the worker to the pool."""
        remaining = worker.budget.cooldown_remaining_s
        if remaining > 0:
            logger.info(
                "Worker %d cooling down for %.0fs before returning to pool",
                worker.worker_id, remaining,
            )
            await asyncio.sleep(remaining + 1.0)  # +1 s safety margin
        worker.status = WorkerStatus.IDLE
        await self._available.put(worker)
        logger.info("Worker %d returned to pool after cooldown", worker.worker_id)

    def set_timing_profile(self, profile: "TimingProfile | str") -> None:
        """Apply a timing profile to all workers in the pool."""
        from linkedin_mcp_server.timing import resolve_profile
        resolved = resolve_profile(profile)
        for worker in self._workers:
            worker.set_timing(resolved)
        logger.info("Pool timing profile set to %s for all workers", resolved.value)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _start_worker(worker: Worker, **kwargs) -> None:
    """Start a single worker, resetting its mouse state on each start."""
    import random
    worker.mouse.x = random.gauss(640.0, 30.0)
    worker.mouse.y = random.gauss(360.0, 20.0)
    await worker.start(**kwargs)


async def _export_worker_cookies(worker: "Worker", registry: Any) -> None:
    """Export updated cookies from the worker's live browser to disk.

    Called as a fire-and-forget task after each successful tool call so that
    any li_at rotation that LinkedIn performed during the session is persisted.
    Failures are logged at DEBUG level and never propagate to the caller.
    """
    try:
        if worker._browser is None:
            return
        exported = await worker._browser.export_cookies(worker.cookie_path)
        if exported:
            registry.record_cookie_export(worker.worker_id)
            logger.debug(
                "Worker %d: cookies refreshed on disk after successful session",
                worker.worker_id,
            )
    except Exception as exc:
        logger.debug(
            "Worker %d: post-session cookie export failed (ignored): %s",
            worker.worker_id, exc,
        )


def _discover_account_dirs(root: Path, count_override: int | None) -> list[Path]:
    """Return sorted account directories under *root*.

    If *count_override* is set, only the first N directories are returned.
    """
    if not root.exists():
        return []

    dirs = sorted(
        d for d in root.iterdir()
        if d.is_dir() and d.name.startswith(_ACCOUNT_DIR_PREFIX)
    )

    if count_override is not None:
        dirs = dirs[:count_override]

    # Validate each directory has the required files
    valid = []
    for d in dirs:
        if not (d / "cookies.json").exists():
            logger.warning(
                "Account directory %s is missing cookies.json — skipping", d
            )
            continue
        profile_dir = d / "profile"
        if not profile_dir.is_dir() or not any(profile_dir.iterdir()):
            logger.warning(
                "Account directory %s has an empty or missing profile/ directory — skipping",
                d,
            )
            continue
        valid.append(d)

    return valid


def _resolve_accounts_root() -> Path:
    """Resolve the accounts root from env or default."""
    env = os.environ.get("LINKEDIN_ACCOUNTS_ROOT", "").strip()
    if env:
        return Path(env).expanduser()
    return _DEFAULT_ACCOUNTS_ROOT


# ---------------------------------------------------------------------------
# Process-level singleton
# ---------------------------------------------------------------------------

_pool: WorkerPool | None = None


async def get_pool() -> WorkerPool:
    """Return the process-level pool, starting it on first call."""
    global _pool
    if _pool is None:
        from linkedin_mcp_server.config import get_config
        from linkedin_mcp_server.timing import resolve_profile
        cfg = get_config()
        timing = resolve_profile(getattr(cfg.server, "timing_profile", None))
        _pool = WorkerPool(timing_profile=timing)
        await _pool.start()
    return _pool


async def close_pool() -> None:
    """Close the process-level pool."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def reset_pool_for_testing() -> None:
    """Reset the pool singleton for test isolation."""
    global _pool
    _pool = None
