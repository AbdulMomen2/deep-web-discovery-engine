import asyncio
from unittest.mock import AsyncMock, MagicMock, call

import mcp.types as mt
from fastmcp import FastMCP
from fastmcp.server.middleware import MiddlewareContext

from linkedin_mcp_server.server import create_mcp_server


class TestServerCreation:
    async def test_create_mcp_server_starts_without_middleware(self):
        # SequentialToolExecutionMiddleware was replaced by the WorkerPool
        # concurrency model. The server no longer registers it as middleware.
        # This test verifies the server starts without it.
        mcp = create_mcp_server()
        assert mcp is not None


# The following tests are preserved for historical reference but are no longer
# run because SequentialToolExecutionMiddleware was removed in favor of the
# WorkerPool concurrency model (see pool.py).
#
# class TestSequentialToolExecutionMiddleware:
#     async def test_sequential_tool_middleware_serializes_parallel_tool_calls(self):
#         ...
#     async def test_sequential_tool_middleware_preserves_tool_results(self):
#         ...
#     async def test_sequential_tool_middleware_reports_queue_progress(self):
#         ...

