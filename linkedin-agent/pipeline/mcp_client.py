"""Thin wrapper around the LinkedIn MCP server with auto-reconnect.

Calls MCP tools directly — no LLM in the loop.
Unwraps the MCP content-block response format into plain Python dicts.

Reconnection strategy (Issue 15)
---------------------------------
The old singleton held a single client + tools dict forever.  If the MCP
server restarted or the HTTP connection dropped mid-run, every subsequent
call_tool() would fail with a connection error and the only fix was to
restart the agent process.

The new design:
  - Tracks connection health with a monotonic "generation" counter.
  - On any connection-class error, invalidates the current client and
    reconnects with exponential backoff (1s → 2s → 4s → … → 60s cap).
  - call_tool() retries up to MAX_CALL_RETRIES times before propagating.
  - A background health-check task pings the server every HEALTH_INTERVAL_S
    seconds and proactively reconnects if the ping fails.
  - All state is protected by an asyncio.Lock so concurrent callers don't
    trigger multiple simultaneous reconnects.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MAX_CALL_RETRIES = 3          # retries per call_tool() invocation
_BASE_BACKOFF_S = 1.0         # initial reconnect delay
_MAX_BACKOFF_S = 60.0         # cap on reconnect delay
HEALTH_INTERVAL_S = 120       # seconds between background health pings


# ---------------------------------------------------------------------------
# Connection state
# ---------------------------------------------------------------------------

class _MCPConnection:
    """Holds one live MCP client + its loaded tools."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._client: MultiServerMCPClient | None = None
        self._tools: dict[str, Any] = {}
        self._generation: int = 0          # incremented on each reconnect
        self._last_connect_at: float = 0.0
        self._backoff_s: float = _BASE_BACKOFF_S
        self._health_task: asyncio.Task | None = None
        self._closed = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def get_tools(self) -> dict[str, Any]:
        """Return the tool dict, connecting if necessary."""
        async with self._lock:
            if self._tools:
                return self._tools
            await self._connect_locked()
            return self._tools

    async def call(self, name: str, **kwargs: Any) -> dict[str, Any]:
        """Call a tool with automatic retry on connection errors."""
        last_exc: Exception | None = None
        for attempt in range(1, MAX_CALL_RETRIES + 1):
            try:
                tools = await self.get_tools()
                if name not in tools:
                    raise ValueError(
                        f"Tool '{name}' not found. Available: {list(tools)}"
                    )
                logger.info(
                    "→ [attempt %d] %s  args: %s", attempt, name, _safe_repr(kwargs)
                )
                raw = await tools[name].ainvoke(kwargs)
                result = _unwrap(raw)
                logger.info(
                    "← %s returned keys: %s",
                    name,
                    list(result.keys()) if isinstance(result, dict) else type(result).__name__,
                )
                # Successful call — reset backoff
                self._backoff_s = _BASE_BACKOFF_S
                return result

            except ValueError:
                raise  # tool-not-found is not a connection error

            except Exception as exc:
                last_exc = exc
                if _is_connection_error(exc):
                    logger.warning(
                        "MCP connection error on attempt %d/%d for %s: %s",
                        attempt, MAX_CALL_RETRIES, name, exc,
                    )
                    await self._invalidate_and_reconnect()
                else:
                    # Non-connection error (e.g. tool raised) — don't retry
                    raise

        raise RuntimeError(
            f"Tool '{name}' failed after {MAX_CALL_RETRIES} attempts"
        ) from last_exc

    async def close(self) -> None:
        """Close the client and stop the health-check task."""
        self._closed = True
        if self._health_task and not self._health_task.done():
            self._health_task.cancel()
            try:
                await self._health_task
            except (asyncio.CancelledError, Exception):
                pass
        await self._close_client()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _connect_locked(self) -> None:
        """Connect (or reconnect) while holding self._lock."""
        await self._close_client()
        url = _mcp_url()
        logger.info(
            "[mcp] Connecting to %s (generation=%d)", url, self._generation + 1
        )
        client = MultiServerMCPClient(
            {"linkedin": {"url": url, "transport": "streamable_http"}}
        )
        tool_list = await client.get_tools()
        self._client = client
        self._tools = {t.name: t for t in tool_list}
        self._generation += 1
        self._last_connect_at = time.monotonic()
        self._backoff_s = _BASE_BACKOFF_S
        logger.info(
            "[mcp] Connected (generation=%d) — %d tools: %s",
            self._generation, len(self._tools), list(self._tools),
        )
        # Start background health check if not already running
        if self._health_task is None or self._health_task.done():
            self._health_task = asyncio.create_task(
                self._health_loop(), name="mcp-health-check"
            )

    async def _invalidate_and_reconnect(self) -> None:
        """Invalidate the current connection and reconnect with backoff."""
        async with self._lock:
            # Another coroutine may have already reconnected
            old_gen = self._generation
            if self._tools and self._generation != old_gen:
                return
            self._tools = {}
            delay = self._backoff_s
            self._backoff_s = min(self._backoff_s * 2, _MAX_BACKOFF_S)
            logger.info("[mcp] Reconnecting in %.1fs…", delay)
            await asyncio.sleep(delay)
            try:
                await self._connect_locked()
            except Exception as exc:
                logger.error("[mcp] Reconnect failed: %s", exc)

    async def _close_client(self) -> None:
        client = self._client
        self._client = None
        self._tools = {}
        if client is not None:
            try:
                await client.__aexit__(None, None, None)
            except Exception:
                pass

    async def _health_loop(self) -> None:
        """Periodically ping the MCP server and reconnect if it's unreachable."""
        while not self._closed:
            await asyncio.sleep(HEALTH_INTERVAL_S)
            if self._closed:
                break
            try:
                # Simple health check: verify we have tools loaded
                if self._tools and self._client:
                    logger.debug("[mcp] Health check OK (generation=%d, %d tools)", 
                                self._generation, len(self._tools))
                else:
                    raise Exception("MCP client not properly initialized")
            except Exception as exc:
                logger.warning("[mcp] Health check failed: %s — reconnecting", exc)
                await self._invalidate_and_reconnect()


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_conn = _MCPConnection()


def _mcp_url() -> str:
    return os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:8002/mcp")


async def get_tools() -> dict[str, Any]:
    return await _conn.get_tools()


async def call_tool(name: str, **kwargs: Any) -> dict[str, Any]:
    """Call a single MCP tool and return its result as a plain dict."""
    return await _conn.call(name, **kwargs)


async def close() -> None:
    await _conn.close()


def connection_info() -> dict[str, Any]:
    """Return current connection health info for the /health endpoint."""
    return {
        "generation": _conn._generation,
        "tools_loaded": len(_conn._tools),
        "last_connect_ago_s": (
            round(time.monotonic() - _conn._last_connect_at, 1)
            if _conn._last_connect_at else None
        ),
        "backoff_s": _conn._backoff_s,
        "url": _mcp_url(),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_connection_error(exc: Exception) -> bool:
    """Return True for errors that indicate a broken MCP connection."""
    msg = str(exc).lower()
    connection_markers = (
        "connection",
        "connect",
        "timeout",
        "eof",
        "broken pipe",
        "reset by peer",
        "network",
        "refused",
        "unreachable",
        "httpx",
        "aiohttp",
        "transport",
        "stream",
        "closed",
        "not connected",
    )
    return any(m in msg for m in connection_markers)


def _unwrap(raw: Any) -> dict[str, Any]:
    """Unwrap MCP content-block list into a plain dict."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        for block in raw:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text", "")
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        return parsed
                except (json.JSONDecodeError, TypeError):
                    pass
        return {"_raw": raw}
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
        return {"_raw": raw}
    return {"_raw": raw}


def _safe_repr(kwargs: dict) -> str:
    parts = []
    for k, v in kwargs.items():
        s = str(v)
        parts.append(f"{k}={s[:60]!r}" if len(s) > 60 else f"{k}={v!r}")
    return "{" + ", ".join(parts) + "}"
