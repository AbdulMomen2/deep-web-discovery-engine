#!/usr/bin/env python3
"""Start the LinkedIn Agent API server.

Usage:
    python run.py
    # or
    uv run run.py
"""

import os
import sys

from dotenv import load_dotenv

load_dotenv()

import uvicorn

host = os.environ.get("API_HOST", "127.0.0.1")
port = int(os.environ.get("API_PORT", "8003"))

if __name__ == "__main__":
    print(f"\n  LinkedIn Agent  →  http://{host}:{port}")
    print(f"  API docs        →  http://{host}:{port}/docs\n")
    uvicorn.run(
        "api.main:app",
        host=host,
        port=port,
        reload="--reload" in sys.argv,
        log_level="info",
    )
