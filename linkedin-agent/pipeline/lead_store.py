"""Persistent lead store: SQLite-backed deduplication, job checkpointing,
seen-URL registry, and retry queue.

Schema additions since v1
--------------------------
bulk_jobs gains:
    started_at      TEXT    — when the first query was processed
    paused          INTEGER — 1 = paused (skip in next_pending_query)

retry_queue
    id              INTEGER PRIMARY KEY AUTOINCREMENT
    job_id          TEXT
    username        TEXT
    url             TEXT
    error           TEXT
    attempt         INTEGER — retry attempt number (1-based)
    queued_at       TEXT
    status          TEXT    — 'pending' | 'done' | 'failed'
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

# Default DB path: alongside the output/ folder
_DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "output", "leads.db"
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    username    TEXT PRIMARY KEY,
    url         TEXT,
    scraped_at  TEXT NOT NULL,
    job_id      TEXT,
    status      TEXT NOT NULL DEFAULT 'ok',
    error       TEXT
);

CREATE TABLE IF NOT EXISTS bulk_jobs (
    job_id          TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    started_at      TEXT,
    status          TEXT NOT NULL DEFAULT 'running',
    paused          INTEGER NOT NULL DEFAULT 0,
    total_queries   INTEGER NOT NULL DEFAULT 0,
    done_queries    INTEGER NOT NULL DEFAULT 0,
    total_leads     INTEGER NOT NULL DEFAULT 0,
    done_leads      INTEGER NOT NULL DEFAULT 0,
    failed_leads    INTEGER NOT NULL DEFAULT 0,
    params          TEXT
);

CREATE TABLE IF NOT EXISTS query_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          TEXT NOT NULL,
    query           TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    result_count    INTEGER,
    attempted_at    TEXT,
    FOREIGN KEY (job_id) REFERENCES bulk_jobs(job_id)
);

CREATE TABLE IF NOT EXISTS retry_queue (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT NOT NULL,
    username    TEXT NOT NULL,
    url         TEXT,
    error       TEXT,
    attempt     INTEGER NOT NULL DEFAULT 1,
    queued_at   TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
);

CREATE INDEX IF NOT EXISTS idx_leads_job_id      ON leads(job_id);
CREATE INDEX IF NOT EXISTS idx_query_queue_job   ON query_queue(job_id, status);
CREATE INDEX IF NOT EXISTS idx_retry_queue_job   ON retry_queue(job_id, status);
"""

# Migration: add columns that didn't exist in earlier schema versions
_MIGRATIONS = [
    "ALTER TABLE bulk_jobs ADD COLUMN started_at TEXT",
    "ALTER TABLE bulk_jobs ADD COLUMN paused INTEGER NOT NULL DEFAULT 0",
]


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class LeadStore:
    """Thread-safe SQLite store for lead deduplication and job checkpointing."""

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path or _DEFAULT_DB_PATH
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        self._local = threading.local()
        self._init_schema()

    # ------------------------------------------------------------------
    # Connection management (one connection per thread)
    # ------------------------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")   # concurrent reads + writes
            conn.execute("PRAGMA synchronous=NORMAL") # safe + fast
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript(_SCHEMA)
        # Run migrations idempotently (ignore "duplicate column" errors)
        for sql in _MIGRATIONS:
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass
        conn.commit()

    # ------------------------------------------------------------------
    # Deduplication
    # ------------------------------------------------------------------

    def is_seen(self, username: str) -> bool:
        """Return True if this username has already been scraped."""
        row = self._conn().execute(
            "SELECT 1 FROM leads WHERE username = ?", (username,)
        ).fetchone()
        return row is not None

    def mark_seen(
        self,
        username: str,
        url: str = "",
        job_id: str | None = None,
        status: str = "ok",
        error: str | None = None,
    ) -> None:
        """Record a username as scraped (INSERT OR REPLACE for idempotency)."""
        self._conn().execute(
            """INSERT OR REPLACE INTO leads
               (username, url, scraped_at, job_id, status, error)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (username, url, _utcnow(), job_id, status, error),
        )
        self._conn().commit()

    def filter_unseen(self, usernames: list[str]) -> list[str]:
        """Return only usernames not yet in the store (preserves order)."""
        if not usernames:
            return []
        placeholders = ",".join("?" * len(usernames))
        seen = {
            row[0]
            for row in self._conn().execute(
                f"SELECT username FROM leads WHERE username IN ({placeholders})",
                usernames,
            )
        }
        return [u for u in usernames if u not in seen]

    def seen_count(self) -> int:
        row = self._conn().execute("SELECT COUNT(*) FROM leads").fetchone()
        return row[0] if row else 0

    # ------------------------------------------------------------------
    # Bulk job management
    # ------------------------------------------------------------------

    def create_job(
        self,
        params: dict[str, Any],
        queries: list[dict[str, Any]],
    ) -> str:
        """Create a new bulk job with a pre-populated query queue.

        Returns the new job_id.
        """
        job_id = str(uuid.uuid4())[:8]
        now = _utcnow()
        conn = self._conn()
        conn.execute(
            """INSERT INTO bulk_jobs
               (job_id, created_at, updated_at, status, total_queries, params)
               VALUES (?, ?, ?, 'running', ?, ?)""",
            (job_id, now, now, len(queries), json.dumps(params)),
        )
        conn.executemany(
            "INSERT INTO query_queue (job_id, query) VALUES (?, ?)",
            [(job_id, json.dumps(q)) for q in queries],
        )
        conn.commit()
        logger.info(
            "[store] Created job %s with %d queries", job_id, len(queries)
        )
        return job_id

    def resume_job(self, job_id: str) -> dict[str, Any] | None:
        """Return job metadata if it exists and is resumable (running/paused)."""
        row = self._conn().execute(
            "SELECT * FROM bulk_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["params"] = json.loads(d["params"] or "{}")
        return d

    def next_pending_query(self, job_id: str) -> tuple[int, dict[str, Any]] | None:
        """Return (query_id, query_dict) for the next pending query, or None.

        Returns None if the job is paused or has no pending queries.
        Also records started_at on the first query processed.
        """
        # Check paused flag
        row = self._conn().execute(
            "SELECT paused FROM bulk_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row and row["paused"]:
            return None

        row = self._conn().execute(
            """SELECT id, query FROM query_queue
               WHERE job_id = ? AND status = 'pending'
               ORDER BY id ASC LIMIT 1""",
            (job_id,),
        ).fetchone()
        if row is None:
            return None

        # Record started_at on first query
        self._conn().execute(
            "UPDATE bulk_jobs SET started_at = COALESCE(started_at, ?) WHERE job_id = ?",
            (_utcnow(), job_id),
        )
        self._conn().commit()
        return row["id"], json.loads(row["query"])

    def mark_query_done(
        self,
        query_id: int,
        result_count: int = 0,
        status: str = "done",
    ) -> None:
        conn = self._conn()
        conn.execute(
            """UPDATE query_queue
               SET status = ?, result_count = ?, attempted_at = ?
               WHERE id = ?""",
            (status, result_count, _utcnow(), query_id),
        )
        conn.execute(
            """UPDATE bulk_jobs
               SET done_queries = done_queries + 1, updated_at = ?
               WHERE job_id = (SELECT job_id FROM query_queue WHERE id = ?)""",
            (_utcnow(), query_id),
        )
        conn.commit()

    def update_job_progress(
        self,
        job_id: str,
        *,
        done_leads: int = 0,
        failed_leads: int = 0,
        total_leads_delta: int = 0,
    ) -> None:
        self._conn().execute(
            """UPDATE bulk_jobs
               SET done_leads    = done_leads    + ?,
                   failed_leads  = failed_leads  + ?,
                   total_leads   = total_leads   + ?,
                   updated_at    = ?
               WHERE job_id = ?""",
            (done_leads, failed_leads, total_leads_delta, _utcnow(), job_id),
        )
        self._conn().commit()

    def finish_job(self, job_id: str, status: str = "done") -> None:
        self._conn().execute(
            "UPDATE bulk_jobs SET status = ?, updated_at = ? WHERE job_id = ?",
            (status, _utcnow(), job_id),
        )
        self._conn().commit()

    def pause_job(self, job_id: str) -> bool:
        """Pause a running job. Returns True if the job existed."""
        cur = self._conn().execute(
            "UPDATE bulk_jobs SET paused = 1, updated_at = ? WHERE job_id = ?",
            (_utcnow(), job_id),
        )
        self._conn().commit()
        return cur.rowcount > 0

    def resume_job_pause(self, job_id: str) -> bool:
        """Clear the paused flag on a job. Returns True if the job existed."""
        cur = self._conn().execute(
            "UPDATE bulk_jobs SET paused = 0, status = 'running', updated_at = ? WHERE job_id = ?",
            (_utcnow(), job_id),
        )
        self._conn().commit()
        return cur.rowcount > 0

    def job_status(self, job_id: str) -> dict[str, Any] | None:
        row = self._conn().execute(
            "SELECT * FROM bulk_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["params"] = json.loads(d["params"] or "{}")
        pending = self._conn().execute(
            "SELECT COUNT(*) FROM query_queue WHERE job_id = ? AND status = 'pending'",
            (job_id,),
        ).fetchone()[0]
        d["pending_queries"] = pending

        # --- ETA calculation ---
        # Uses: done_queries, total_queries, started_at
        eta_seconds: float | None = None
        pct_complete: float | None = None
        total_q = d.get("total_queries") or 0
        done_q = d.get("done_queries") or 0
        started_at_str = d.get("started_at")
        if total_q > 0:
            pct_complete = round(done_q / total_q * 100, 1)
        if started_at_str and done_q > 0 and total_q > done_q:
            try:
                started_ts = datetime.fromisoformat(started_at_str).timestamp()
                elapsed = time.time() - started_ts
                rate = done_q / elapsed  # queries per second
                remaining_q = total_q - done_q
                eta_seconds = round(remaining_q / rate) if rate > 0 else None
            except Exception:
                pass

        d["pct_complete"] = pct_complete
        d["eta_seconds"] = eta_seconds
        d["eta_human"] = _format_eta(eta_seconds)

        # Retry queue stats
        retry_pending = self._conn().execute(
            "SELECT COUNT(*) FROM retry_queue WHERE job_id = ? AND status = 'pending'",
            (job_id,),
        ).fetchone()[0]
        d["retry_pending"] = retry_pending
        return d

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM bulk_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["params"] = json.loads(d["params"] or "{}")
            result.append(d)
        return result

    def pending_query_count(self, job_id: str) -> int:
        row = self._conn().execute(
            "SELECT COUNT(*) FROM query_queue WHERE job_id = ? AND status = 'pending'",
            (job_id,),
        ).fetchone()
        return row[0] if row else 0

    def failed_leads(self, job_id: str) -> list[dict[str, Any]]:
        """Return leads that errored for a given job (for retry)."""
        rows = self._conn().execute(
            "SELECT username, url, error FROM leads WHERE job_id = ? AND status = 'error'",
            (job_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Retry queue
    # ------------------------------------------------------------------

    def enqueue_retry(
        self,
        job_id: str,
        username: str,
        url: str = "",
        error: str = "",
        attempt: int = 1,
    ) -> None:
        """Add a failed profile to the retry queue."""
        self._conn().execute(
            """INSERT INTO retry_queue (job_id, username, url, error, attempt, queued_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (job_id, username, url, error, attempt, _utcnow()),
        )
        self._conn().commit()

    def next_retry(self, job_id: str) -> tuple[int, str, str, int] | None:
        """Return (retry_id, username, url, attempt) for the next pending retry."""
        row = self._conn().execute(
            """SELECT id, username, url, attempt FROM retry_queue
               WHERE job_id = ? AND status = 'pending'
               ORDER BY id ASC LIMIT 1""",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return row["id"], row["username"], row["url"], row["attempt"]

    def mark_retry_done(self, retry_id: int, status: str = "done") -> None:
        self._conn().execute(
            "UPDATE retry_queue SET status = ? WHERE id = ?",
            (status, retry_id),
        )
        self._conn().commit()

    def retry_queue_stats(self, job_id: str) -> dict[str, int]:
        rows = self._conn().execute(
            """SELECT status, COUNT(*) as cnt FROM retry_queue
               WHERE job_id = ? GROUP BY status""",
            (job_id,),
        ).fetchall()
        return {r["status"]: r["cnt"] for r in rows}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _format_eta(seconds: float | None) -> str | None:
    """Format ETA seconds into a human-readable string."""
    if seconds is None:
        return None
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m {s}s"
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    return f"{h}h {m}m"


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_store: LeadStore | None = None


def get_store(db_path: str | None = None) -> LeadStore:
    """Return the process-level LeadStore singleton."""
    global _store
    if _store is None:
        _store = LeadStore(db_path)
    return _store
