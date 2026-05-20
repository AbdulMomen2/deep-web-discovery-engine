"""
worker.py — subprocess entry point for the scraper API.

stdout  → pure JSON only (read by api.py)
stderr  → all logging (pop.py + this script)

Usage (internal):
    python worker.py <query> [total] [headless]
"""

import json
import logging
import sys


def main():
    # ── Redirect ALL logging to stderr so stdout stays pure JSON ──────────
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.StreamHandler(sys.stderr)],
        force=True,          # override any handler pop.py already set up
    )

    if len(sys.argv) < 2:
        json.dump({"error": "Usage: worker.py <query> [total] [headless]"}, sys.stdout)
        sys.exit(1)

    query    = sys.argv[1]
    total    = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] not in ("None", "0", "") else None
    headless = sys.argv[3].lower() != "false" if len(sys.argv) > 3 else True

    # total=0 from the API means "no limit" — treat as None
    if total == 0:
        total = None

    try:
        from pop import main_programmatic
        results = main_programmatic(query, total, headless)
        json.dump(results, sys.stdout, ensure_ascii=False)
        sys.stdout.flush()
        sys.exit(0)
    except Exception as exc:
        logging.exception("main_programmatic failed")
        json.dump({"error": str(exc)}, sys.stdout, ensure_ascii=False)
        sys.stdout.flush()
        sys.exit(1)


if __name__ == "__main__":
    main()