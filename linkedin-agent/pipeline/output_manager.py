"""Output manager: saves scraped LinkedIn data with SQLite-backed structured
storage and on-demand CSV export.

Architecture
------------
Two-tier storage:

  Tier 1 — Raw JSON files (unchanged from original)
    output/<search_term>/<category>/<id>.json
    Preserves the full scraped payload for reprocessing.

  Tier 2 — SQLite structured store  (output/leads.db, shared with LeadStore)
    Tables: person_profiles, company_profiles, jobs
    Indexed, queryable, filterable.  No per-row file I/O.
    CSV export is a single SQL query — no OOM risk at 100k rows.

Why this matters at scale
--------------------------
- 100k individual .json files in one directory is fine (ext4/APFS handle it).
- The old profiles.csv was rewritten from scratch on every batch save —
  O(n²) at scale and not safe for concurrent writes.
- The new approach appends rows to SQLite atomically; concurrent writers
  are serialised by SQLite's WAL mode without data loss.
- Filtering ("give me all leads from company X") is a single SQL WHERE clause
  instead of reading every JSON file.

Backward compatibility
----------------------
All existing public function signatures are preserved.  Callers that only
use save_person_profile / save_people_batch / save_job / save_jobs_batch /
save_company_profile need no changes.

The old per-batch profiles.csv is no longer written during save — use the
/export/csv endpoint (or export_leads_csv / export_jobs_csv) which streams
directly from SQLite.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Iterator

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_OUTPUT_ROOT = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output")
_DB_PATH = os.path.join(_OUTPUT_ROOT, "leads.db")

# Category folder names (kept for JSON file layout)
CATEGORY_COMPANY_PROFILE = "company_profile"
CATEGORY_JOBS = "jobs"
CATEGORY_PERSONAL_PROFILES = "personal_profiles"
CATEGORY_POSTS = "posts"
CATEGORY_COMMENTS = "comments"
CATEGORY_LIKES = "likes"

# ---------------------------------------------------------------------------
# SQLite structured store
# ---------------------------------------------------------------------------

_STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS person_profiles (
    username        TEXT PRIMARY KEY,
    url             TEXT,
    search_term     TEXT,
    scraped_at      TEXT NOT NULL,
    -- structured fields (flattened for querying)
    name            TEXT,
    headline        TEXT,
    location        TEXT,
    about           TEXT,
    current_company TEXT,
    current_title   TEXT,
    email           TEXT,
    phone           TEXT,
    connections     TEXT,
    skills          TEXT,   -- JSON array
    experience      TEXT,   -- JSON array
    education       TEXT,   -- JSON array
    raw_json        TEXT    -- full record as JSON
);

CREATE TABLE IF NOT EXISTS company_profiles (
    company         TEXT PRIMARY KEY,
    url             TEXT,
    search_term     TEXT,
    scraped_at      TEXT NOT NULL,
    name            TEXT,
    tagline         TEXT,
    industry        TEXT,
    size            TEXT,
    headquarters    TEXT,
    founded         TEXT,
    website         TEXT,
    about           TEXT,
    followers       TEXT,
    raw_json        TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id          TEXT PRIMARY KEY,
    url             TEXT,
    search_term     TEXT,
    scraped_at      TEXT NOT NULL,
    title           TEXT,
    company         TEXT,
    location        TEXT,
    work_type       TEXT,
    employment_type TEXT,
    posted_date     TEXT,
    salary          TEXT,
    description     TEXT,
    raw_json        TEXT
);

CREATE INDEX IF NOT EXISTS idx_persons_search_term  ON person_profiles(search_term);
CREATE INDEX IF NOT EXISTS idx_persons_company      ON person_profiles(current_company);
CREATE INDEX IF NOT EXISTS idx_persons_location     ON person_profiles(location);
CREATE INDEX IF NOT EXISTS idx_jobs_search_term     ON jobs(search_term);
CREATE INDEX IF NOT EXISTS idx_jobs_company         ON jobs(company);
CREATE INDEX IF NOT EXISTS idx_companies_search     ON company_profiles(search_term);
"""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class _StructuredStore:
    """Thread-safe SQLite store for structured lead data."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._local = threading.local()
        self._init()

    def _conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return self._local.conn

    def _init(self) -> None:
        self._conn().executescript(_STORE_SCHEMA)
        self._conn().commit()

    # ------------------------------------------------------------------
    # Person profiles
    # ------------------------------------------------------------------

    def upsert_person(self, search_term: str, record: dict[str, Any]) -> None:
        s = record.get("structured") or {}
        self._conn().execute(
            """INSERT OR REPLACE INTO person_profiles
               (username, url, search_term, scraped_at,
                name, headline, location, about,
                current_company, current_title, email, phone,
                connections, skills, experience, education, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                record.get("username", ""),
                record.get("url", ""),
                search_term,
                _utcnow(),
                s.get("name"),
                s.get("headline"),
                s.get("location"),
                s.get("about"),
                s.get("current_company"),
                s.get("current_title"),
                s.get("email"),
                s.get("phone"),
                s.get("connections"),
                json.dumps(s.get("skills") or [], ensure_ascii=False),
                json.dumps(s.get("experience") or [], ensure_ascii=False),
                json.dumps(s.get("education") or [], ensure_ascii=False),
                json.dumps(record, ensure_ascii=False),
            ),
        )
        self._conn().commit()

    def upsert_people_batch(
        self, search_term: str, records: list[dict[str, Any]]
    ) -> None:
        now = _utcnow()
        rows = []
        for record in records:
            s = record.get("structured") or {}
            rows.append((
                record.get("username", ""),
                record.get("url", ""),
                search_term,
                now,
                s.get("name"),
                s.get("headline"),
                s.get("location"),
                s.get("about"),
                s.get("current_company"),
                s.get("current_title"),
                s.get("email"),
                s.get("phone"),
                s.get("connections"),
                json.dumps(s.get("skills") or [], ensure_ascii=False),
                json.dumps(s.get("experience") or [], ensure_ascii=False),
                json.dumps(s.get("education") or [], ensure_ascii=False),
                json.dumps(record, ensure_ascii=False),
            ))
        self._conn().executemany(
            """INSERT OR REPLACE INTO person_profiles
               (username, url, search_term, scraped_at,
                name, headline, location, about,
                current_company, current_title, email, phone,
                connections, skills, experience, education, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        self._conn().commit()

    # ------------------------------------------------------------------
    # Company profiles
    # ------------------------------------------------------------------

    def upsert_company(self, search_term: str, record: dict[str, Any]) -> None:
        s = record.get("structured") or {}
        self._conn().execute(
            """INSERT OR REPLACE INTO company_profiles
               (company, url, search_term, scraped_at,
                name, tagline, industry, size, headquarters,
                founded, website, about, followers, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                record.get("company", ""),
                record.get("url", ""),
                search_term,
                _utcnow(),
                s.get("name"),
                s.get("tagline"),
                s.get("industry"),
                s.get("size"),
                s.get("headquarters"),
                s.get("founded"),
                s.get("website"),
                s.get("about"),
                s.get("followers"),
                json.dumps(record, ensure_ascii=False),
            ),
        )
        self._conn().commit()

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def upsert_job(self, search_term: str, record: dict[str, Any]) -> None:
        s = record.get("structured") or {}
        self._conn().execute(
            """INSERT OR REPLACE INTO jobs
               (job_id, url, search_term, scraped_at,
                title, company, location, work_type,
                employment_type, posted_date, salary, description, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                record.get("job_id", ""),
                record.get("url", ""),
                search_term,
                _utcnow(),
                s.get("title"),
                s.get("company"),
                s.get("location"),
                s.get("work_type"),
                s.get("employment_type"),
                s.get("posted_date"),
                s.get("salary"),
                s.get("description"),
                json.dumps(record, ensure_ascii=False),
            ),
        )
        self._conn().commit()

    def upsert_jobs_batch(
        self, search_term: str, records: list[dict[str, Any]]
    ) -> None:
        now = _utcnow()
        rows = []
        for record in records:
            s = record.get("structured") or {}
            rows.append((
                record.get("job_id", ""),
                record.get("url", ""),
                search_term,
                now,
                s.get("title"),
                s.get("company"),
                s.get("location"),
                s.get("work_type"),
                s.get("employment_type"),
                s.get("posted_date"),
                s.get("salary"),
                s.get("description"),
                json.dumps(record, ensure_ascii=False),
            ))
        self._conn().executemany(
            """INSERT OR REPLACE INTO jobs
               (job_id, url, search_term, scraped_at,
                title, company, location, work_type,
                employment_type, posted_date, salary, description, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        self._conn().commit()

    # ------------------------------------------------------------------
    # Streaming CSV export (no OOM — yields rows one at a time)
    # ------------------------------------------------------------------

    def stream_persons_csv(
        self,
        search_term: str | None = None,
        company_filter: str | None = None,
        location_filter: str | None = None,
    ) -> Iterator[str]:
        """Yield CSV lines for person profiles matching the given filters.

        Uses a generator so the caller can stream directly to HTTP without
        loading all rows into memory.
        """
        conditions = []
        params: list[Any] = []
        if search_term:
            conditions.append("search_term = ?")
            params.append(search_term)
        if company_filter:
            conditions.append("current_company LIKE ?")
            params.append(f"%{company_filter}%")
        if location_filter:
            conditions.append("location LIKE ?")
            params.append(f"%{location_filter}%")

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT username, url, search_term, scraped_at,
                   name, headline, location, about,
                   current_company, current_title, email, phone,
                   connections, skills
            FROM person_profiles {where}
            ORDER BY scraped_at DESC
        """
        buf = io.StringIO()
        writer = csv.writer(buf)
        # Header
        writer.writerow([
            "username", "url", "search_term", "scraped_at",
            "name", "headline", "location", "about",
            "current_company", "current_title", "email", "phone",
            "connections", "skills",
        ])
        yield buf.getvalue()
        buf.truncate(0)
        buf.seek(0)

        cursor = self._conn().execute(sql, params)
        for row in cursor:
            writer.writerow(list(row))
            yield buf.getvalue()
            buf.truncate(0)
            buf.seek(0)

    def stream_jobs_csv(self, search_term: str | None = None) -> Iterator[str]:
        """Yield CSV lines for jobs matching the given search_term."""
        conditions = []
        params: list[Any] = []
        if search_term:
            conditions.append("search_term = ?")
            params.append(search_term)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT job_id, url, search_term, scraped_at,
                   title, company, location, work_type,
                   employment_type, posted_date, salary, description
            FROM jobs {where}
            ORDER BY scraped_at DESC
        """
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "job_id", "url", "search_term", "scraped_at",
            "title", "company", "location", "work_type",
            "employment_type", "posted_date", "salary", "description",
        ])
        yield buf.getvalue()
        buf.truncate(0)
        buf.seek(0)

        cursor = self._conn().execute(sql, params)
        for row in cursor:
            writer.writerow(list(row))
            yield buf.getvalue()
            buf.truncate(0)
            buf.seek(0)

    def count_persons(self, search_term: str | None = None) -> int:
        if search_term:
            row = self._conn().execute(
                "SELECT COUNT(*) FROM person_profiles WHERE search_term = ?",
                (search_term,),
            ).fetchone()
        else:
            row = self._conn().execute(
                "SELECT COUNT(*) FROM person_profiles"
            ).fetchone()
        return row[0] if row else 0

    def count_jobs(self, search_term: str | None = None) -> int:
        if search_term:
            row = self._conn().execute(
                "SELECT COUNT(*) FROM jobs WHERE search_term = ?",
                (search_term,),
            ).fetchone()
        else:
            row = self._conn().execute("SELECT COUNT(*) FROM jobs").fetchone()
        return row[0] if row else 0

    def query_persons(
        self,
        search_term: str | None = None,
        company: str | None = None,
        location: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Return person rows as dicts for API responses."""
        conditions = []
        params: list[Any] = []
        if search_term:
            conditions.append("search_term = ?")
            params.append(search_term)
        if company:
            conditions.append("current_company LIKE ?")
            params.append(f"%{company}%")
        if location:
            conditions.append("location LIKE ?")
            params.append(f"%{location}%")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params += [limit, offset]
        rows = self._conn().execute(
            f"""SELECT username, url, name, headline, location, current_company,
                       current_title, email, phone, connections, scraped_at
                FROM person_profiles {where}
                ORDER BY scraped_at DESC LIMIT ? OFFSET ?""",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_store: _StructuredStore | None = None


def _get_store() -> _StructuredStore:
    global _store
    if _store is None:
        _store = _StructuredStore(_DB_PATH)
    return _store


# ---------------------------------------------------------------------------
# Helpers (unchanged)
# ---------------------------------------------------------------------------

def _sanitise(name: str) -> str:
    name = re.sub(r"https?://", "", name)
    name = re.sub(r"[^\w\-.]", "_", name)
    name = re.sub(r"_+", "_", name)
    name = name.strip("_. ")
    return name[:80] or "unknown"


def _category_dir(search_term: str, category: str) -> str:
    folder = os.path.join(_OUTPUT_ROOT, _sanitise(search_term), category)
    os.makedirs(folder, exist_ok=True)
    return folder


def _write_json(path: str, data: Any) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    logger.debug("[output] JSON → %s", path)


def _flatten(record: dict[str, Any]) -> dict[str, str]:
    """Flatten a nested result dict into a single-level string dict."""
    out: dict[str, str] = {}
    for key in ("username", "company", "job_id", "url", "error", "query", "location"):
        val = record.get(key)
        if val is not None:
            out[key] = str(val)
    for k, v in (record.get("structured") or {}).items():
        if isinstance(v, list):
            out[k] = json.dumps(v, ensure_ascii=False) if v and isinstance(v[0], dict) else "; ".join(str(i) for i in v)
        elif isinstance(v, dict):
            out[k] = json.dumps(v, ensure_ascii=False)
        elif v is None:
            out[k] = ""
        else:
            out[k] = str(v)
    return out


# ---------------------------------------------------------------------------
# Public save functions
# ---------------------------------------------------------------------------

def save_company_profile(search_term: str, result: dict[str, Any]) -> str:
    """Save a company profile — JSON file + SQLite row."""
    folder = _category_dir(search_term, CATEGORY_COMPANY_PROFILE)
    company_id = _sanitise(result.get("company") or search_term)
    _write_json(os.path.join(folder, f"{company_id}.json"), result)
    _get_store().upsert_company(search_term, result)
    return folder


def save_job(search_term: str, result: dict[str, Any]) -> str:
    """Save a single job — JSON file + SQLite row."""
    folder = _category_dir(search_term, CATEGORY_JOBS)
    job_id = _sanitise(result.get("job_id") or "job")
    _write_json(os.path.join(folder, f"{job_id}.json"), result)
    _get_store().upsert_job(search_term, result)
    return folder


def save_jobs_batch(search_term: str, results: list[dict[str, Any]]) -> str:
    """Save a list of jobs — individual JSON files + batch SQLite upsert."""
    folder = _category_dir(search_term, CATEGORY_JOBS)
    for result in results:
        job_id = _sanitise(result.get("job_id") or "job")
        _write_json(os.path.join(folder, f"{job_id}.json"), result)
    _get_store().upsert_jobs_batch(search_term, results)
    logger.info("[output] Saved %d jobs to DB (search_term=%r)", len(results), search_term)
    return folder


def save_person_profile(search_term: str, result: dict[str, Any]) -> str:
    """Save a single person profile — JSON file + SQLite row."""
    folder = _category_dir(search_term, CATEGORY_PERSONAL_PROFILES)
    username = _sanitise(result.get("username") or "profile")
    _write_json(os.path.join(folder, f"{username}.json"), result)
    _get_store().upsert_person(search_term, result)
    return folder


def save_people_batch(search_term: str, results: list[dict[str, Any]]) -> str:
    """Save a list of person profiles — individual JSON files + batch SQLite upsert.

    The old per-batch profiles.csv is no longer written here.
    Use export_leads_csv() or the /export/csv endpoint for CSV output.
    """
    folder = _category_dir(search_term, CATEGORY_PERSONAL_PROFILES)
    for result in results:
        username = _sanitise(result.get("username") or "profile")
        _write_json(os.path.join(folder, f"{username}.json"), result)
    _get_store().upsert_people_batch(search_term, results)
    logger.info(
        "[output] Saved %d profiles to DB (search_term=%r)", len(results), search_term
    )
    return folder


def save_posts(search_term: str, entity_id: str, posts: list[dict[str, Any]]) -> str:
    folder = _category_dir(search_term, CATEGORY_POSTS)
    entity = _sanitise(entity_id)
    _write_json(os.path.join(folder, f"{entity}_posts.json"), posts)
    return folder


def save_comments(search_term: str, entity_id: str, comments: list[dict[str, Any]]) -> str:
    folder = _category_dir(search_term, CATEGORY_COMMENTS)
    entity = _sanitise(entity_id)
    _write_json(os.path.join(folder, f"{entity}_comments.json"), comments)
    return folder


def save_likes(search_term: str, entity_id: str, likes: list[dict[str, Any]]) -> str:
    folder = _category_dir(search_term, CATEGORY_LIKES)
    entity = _sanitise(entity_id)
    _write_json(os.path.join(folder, f"{entity}_likes.json"), likes)
    return folder


def save_search_result(search_term: str, category: str, result: dict[str, Any]) -> str:
    if category == CATEGORY_COMPANY_PROFILE:
        return save_company_profile(search_term, result)
    if category == CATEGORY_JOBS:
        return save_job(search_term, result)
    if category == CATEGORY_PERSONAL_PROFILES:
        return save_person_profile(search_term, result)
    if category == CATEGORY_POSTS:
        entity = result.get("username") or result.get("company") or search_term
        return save_posts(search_term, entity, result.get("posts") or [result])
    if category == CATEGORY_COMMENTS:
        entity = result.get("username") or result.get("company") or search_term
        return save_comments(search_term, entity, result.get("comments") or [result])
    if category == CATEGORY_LIKES:
        entity = result.get("username") or result.get("company") or search_term
        return save_likes(search_term, entity, result.get("likes") or [result])
    raise ValueError(f"Unknown category: {category!r}")


# ---------------------------------------------------------------------------
# Export helpers (used by API endpoints)
# ---------------------------------------------------------------------------

def export_leads_csv(
    search_term: str | None = None,
    company_filter: str | None = None,
    location_filter: str | None = None,
) -> Iterator[str]:
    """Stream CSV rows for person profiles — safe at any scale."""
    return _get_store().stream_persons_csv(
        search_term=search_term,
        company_filter=company_filter,
        location_filter=location_filter,
    )


def export_jobs_csv(search_term: str | None = None) -> Iterator[str]:
    """Stream CSV rows for jobs."""
    return _get_store().stream_jobs_csv(search_term=search_term)


def query_leads(
    search_term: str | None = None,
    company: str | None = None,
    location: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return person lead rows as dicts (for API JSON responses)."""
    return _get_store().query_persons(
        search_term=search_term,
        company=company,
        location=location,
        limit=limit,
        offset=offset,
    )


def db_stats() -> dict[str, Any]:
    """Return row counts for all tables."""
    store = _get_store()
    return {
        "total_persons": store.count_persons(),
        "total_jobs": store.count_jobs(),
        "db_path": _DB_PATH,
    }


def output_root() -> str:
    return os.path.abspath(_OUTPUT_ROOT)
