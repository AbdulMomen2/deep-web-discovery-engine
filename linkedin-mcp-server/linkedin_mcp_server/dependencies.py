"""Helpers used by MCP tools after bootstrap gating."""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, NoReturn

from fastmcp import Context

from linkedin_mcp_server.bootstrap import (
    RuntimePolicy,
    ensure_tool_ready_or_raise,
    get_runtime_policy,
    invalidate_auth_and_trigger_relogin,
)
from linkedin_mcp_server.core.exceptions import AuthenticationError, NetworkError
from linkedin_mcp_server.drivers.browser import (
    close_browser,
    ensure_authenticated,
    get_or_create_browser,
)
from linkedin_mcp_server.error_handler import raise_tool_error
from linkedin_mcp_server.exceptions import (
    DockerHostLoginRequiredError,
    LinuxBrowserDependencyError,
)
from linkedin_mcp_server.pool import get_pool
from linkedin_mcp_server.scraping import LinkedInExtractor
from linkedin_mcp_server.worker import Worker

logger = logging.getLogger(__name__)


def _is_linux_browser_dependency_error(error: Exception) -> bool:
    message = str(error).lower()
    markers = (
        "host system is missing dependencies",
        "install-deps",
        "shared libraries",
        "libnss3",
        "libatk",
    )
    return any(marker in message for marker in markers)


async def handle_auth_error(
    error: AuthenticationError,
    ctx: Context | None,
) -> NoReturn:
    """Close the stale browser and trigger interactive re-login.

    In Docker mode a GUI browser cannot be opened, so we raise
    ``DockerHostLoginRequiredError`` for a consistent user message.
    """
    if get_runtime_policy() == RuntimePolicy.DOCKER:
        raise DockerHostLoginRequiredError(
            "No valid LinkedIn session is available in Docker. "
            "Run --login on the host machine to create a session, "
            "then retry this tool."
        ) from error

    logger.warning("Stale session detected; closing browser and triggering re-login")
    try:
        await close_browser()
    except Exception as close_exc:
        logger.warning("Failed to close stale browser (ignored): %s", close_exc)
    await invalidate_auth_and_trigger_relogin(ctx)  # always raises


async def get_ready_extractor(
    ctx: Context | None,
    *,
    tool_name: str,
) -> LinkedInExtractor:
    """Run bootstrap gating, then acquire an authenticated extractor.

    In single-worker (legacy) mode this behaves exactly as before.
    In multi-worker (pool) mode this acquires a free worker from the pool.
    The caller receives a plain ``LinkedInExtractor`` in both cases.

    NOTE: In pool mode the worker is held for the duration of the tool call
    via the ``_pool_worker_context`` context manager.  Use
    ``get_ready_extractor_with_worker`` when you need explicit worker access.
    """
    try:
        await ensure_tool_ready_or_raise(tool_name, ctx)
        browser = await get_or_create_browser()
        await ensure_authenticated()
        return LinkedInExtractor(browser.page)
    except AuthenticationError as e:
        await handle_auth_error(e, ctx)  # always raises
    except Exception as e:
        if isinstance(e, NetworkError) and _is_linux_browser_dependency_error(e):
            raise_tool_error(
                LinuxBrowserDependencyError(
                    "Chromium could not start because required system libraries are missing on this Linux host. Install the needed browser dependencies or use the Docker setup instead."
                ),
                tool_name,
            )
        raise_tool_error(e, tool_name)  # NoReturn


@asynccontextmanager
async def pool_worker_context(
    ctx: Context | None,
    *,
    tool_name: str,
    acquire_timeout: float = 120.0,
) -> AsyncIterator[tuple[Worker, LinkedInExtractor]]:
    """Acquire a worker from the pool and yield (worker, extractor).

    This is the pool-aware replacement for ``get_ready_extractor``.
    Use this in tool handlers when you want true parallelism across accounts.

    The worker is automatically released when the context exits.

    Example::

        async with pool_worker_context(ctx, tool_name="get_person_profile") as (worker, extractor):
            result = await extractor.scrape_person(username, sections)

    Args:
        ctx:             FastMCP context for progress reporting.
        tool_name:       Name of the calling tool (for error messages).
        acquire_timeout: Seconds to wait for a free worker before timing out.
    """
    try:
        await ensure_tool_ready_or_raise(tool_name, ctx)
        pool = await get_pool()
    except AuthenticationError as e:
        await handle_auth_error(e, ctx)  # always raises
    except Exception as e:
        if isinstance(e, NetworkError) and _is_linux_browser_dependency_error(e):
            raise_tool_error(
                LinuxBrowserDependencyError(
                    "Chromium could not start because required system libraries are missing on this Linux host. Install the needed browser dependencies or use the Docker setup instead."
                ),
                tool_name,
            )
        raise_tool_error(e, tool_name)  # NoReturn

    try:
        async with pool.acquire(timeout=acquire_timeout) as worker:
            extractor = worker.make_extractor()
            yield worker, extractor
    except asyncio.TimeoutError:
        raise_tool_error(
            TimeoutError(
                f"All {pool.size} workers are busy. "
                f"No worker became available within {acquire_timeout:.0f}s."
            ),
            tool_name,
        )
    except AuthenticationError as e:
        await handle_auth_error(e, ctx)  # always raises
    except Exception as e:
        raise_tool_error(e, tool_name)  # NoReturn
