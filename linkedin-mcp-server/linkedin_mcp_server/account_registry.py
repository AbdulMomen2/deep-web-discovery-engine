"""Multi-account registry: manages the full lifecycle of account slots.

Problem
-------
The original design had a single ``cookies.json`` and a single profile dir.
Scaling to N accounts means N independent cookie stores, each needing:

  - Health checks (is the session still valid?)
  - Cookie refresh (re-export after a successful session)
  - Stale detection (cookie file older than N days → flag for re-login)
  - Status reporting (which accounts are healthy, cooling, or expired)

This module provides ``AccountRegistry``, which wraps the accounts root
directory and exposes per-slot health management.

Layout on disk
--------------
    ~/.linkedin-mcp/accounts/
        account-0/
            profile/            ← Patchright browser profile
            cookies.json        ← portable auth export
            registry.json       ← slot metadata (health, last_seen, etc.)
        account-1/
            ...

``registry.json`` schema::

    {
        "slot": 0,
        "created_at": "2025-01-01T00:00:00Z",
        "last_healthy_at": "2025-04-20T12:00:00Z",
        "last_cookie_export_at": "2025-04-20T12:00:00Z",
        "consecutive_failures": 0,
        "status": "healthy"   # healthy | stale | expired | unknown
    }

Usage
-----
    registry = AccountRegistry()
    slots = registry.list_slots()
    for slot in slots:
        print(slot.status, slot.last_healthy_at)

    # After a successful worker session:
    registry.record_healthy(worker_id=0)

    # After a detected auth failure:
    registry.record_failure(worker_id=0)

    # Check which slots need re-login:
    expired = registry.expired_slots()
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from linkedin_mcp_server.common_utils import secure_write_text, utcnow_iso
from linkedin_mcp_server.pool import _DEFAULT_ACCOUNTS_ROOT, _ACCOUNT_DIR_PREFIX

logger = logging.getLogger(__name__)

_REGISTRY_FILE = "registry.json"
_COOKIES_FILE = "cookies.json"
_PROFILE_DIR = "profile"

# A slot is considered stale if cookies haven't been refreshed in this many days
_STALE_AFTER_DAYS = 7

SlotStatus = Literal["healthy", "stale", "expired", "unknown"]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class AccountSlot:
    """Metadata for one account slot."""

    slot: int
    account_dir: Path
    created_at: str = ""
    last_healthy_at: str = ""
    last_cookie_export_at: str = ""
    consecutive_failures: int = 0
    status: SlotStatus = "unknown"

    @property
    def profile_dir(self) -> Path:
        return self.account_dir / _PROFILE_DIR

    @property
    def cookie_path(self) -> Path:
        return self.account_dir / _COOKIES_FILE

    @property
    def registry_path(self) -> Path:
        return self.account_dir / _REGISTRY_FILE

    @property
    def has_cookies(self) -> bool:
        return self.cookie_path.exists() and self.cookie_path.stat().st_size > 10

    @property
    def has_profile(self) -> bool:
        return self.profile_dir.is_dir() and any(self.profile_dir.iterdir())

    def is_ready(self) -> bool:
        """True if the slot has both a profile and cookies."""
        return self.has_cookies and self.has_profile

    def to_dict(self) -> dict:
        return {
            "slot": self.slot,
            "account_dir": str(self.account_dir),
            "created_at": self.created_at,
            "last_healthy_at": self.last_healthy_at,
            "last_cookie_export_at": self.last_cookie_export_at,
            "consecutive_failures": self.consecutive_failures,
            "status": self.status,
            "has_cookies": self.has_cookies,
            "has_profile": self.has_profile,
            "is_ready": self.is_ready(),
        }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class AccountRegistry:
    """Manages the full lifecycle of account slots under *accounts_root*.

    Thread safety
    -------------
    ``record_healthy``, ``record_failure``, and ``record_cookie_export`` all
    perform a read-modify-write on ``registry.json``.  In multi-worker mode
    two workers can call these simultaneously for the same slot, causing the
    second write to overwrite the first's changes.

    A per-slot ``threading.Lock`` serialises all writes to the same slot.
    Reads (``list_slots``, ``get_slot``) are not locked because they are
    idempotent and the underlying ``secure_write_text`` uses ``os.replace``
    for atomic file writes.

    Args:
        accounts_root: Root directory containing ``account-N`` subdirectories.
                       Defaults to ``~/.linkedin-mcp/accounts``.
        stale_after_days: Number of days without a cookie refresh before a
                          slot is marked stale.
    """

    def __init__(
        self,
        accounts_root: Path | None = None,
        *,
        stale_after_days: int = _STALE_AFTER_DAYS,
    ) -> None:
        self._root = accounts_root or _DEFAULT_ACCOUNTS_ROOT
        self._stale_after_days = stale_after_days
        # Per-slot locks: keyed by slot index, created on demand
        self._slot_locks: dict[int, threading.Lock] = {}
        self._locks_lock = threading.Lock()  # protects _slot_locks dict

    def _slot_lock(self, slot_idx: int) -> threading.Lock:
        """Return (creating if needed) the lock for a specific slot."""
        with self._locks_lock:
            if slot_idx not in self._slot_locks:
                self._slot_locks[slot_idx] = threading.Lock()
            return self._slot_locks[slot_idx]

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def list_slots(self) -> list[AccountSlot]:
        """Return all discovered account slots, sorted by slot index."""
        if not self._root.exists():
            return []

        slots = []
        for d in sorted(self._root.iterdir()):
            if not d.is_dir() or not d.name.startswith(_ACCOUNT_DIR_PREFIX):
                continue
            try:
                idx = int(d.name[len(_ACCOUNT_DIR_PREFIX):])
            except ValueError:
                continue
            slot = self._load_slot(idx, d)
            slots.append(slot)
        return slots

    def get_slot(self, worker_id: int) -> AccountSlot | None:
        """Return the slot for a specific worker ID, or None if not found."""
        account_dir = self._root / f"{_ACCOUNT_DIR_PREFIX}{worker_id}"
        if not account_dir.is_dir():
            return None
        return self._load_slot(worker_id, account_dir)

    def healthy_slots(self) -> list[AccountSlot]:
        """Return slots that are ready and not expired."""
        return [s for s in self.list_slots() if s.status in ("healthy", "unknown") and s.is_ready()]

    def expired_slots(self) -> list[AccountSlot]:
        """Return slots that need re-login."""
        return [s for s in self.list_slots() if s.status == "expired"]

    def stale_slots(self) -> list[AccountSlot]:
        """Return slots whose cookies haven't been refreshed recently."""
        return [s for s in self.list_slots() if s.status == "stale"]

    # ------------------------------------------------------------------
    # Lifecycle events
    # ------------------------------------------------------------------

    def record_healthy(self, worker_id: int) -> None:
        """Record a successful authenticated request for a worker."""
        with self._slot_lock(worker_id):
            slot = self.get_slot(worker_id)
            if slot is None:
                return
            now = utcnow_iso()
            slot.last_healthy_at = now
            slot.consecutive_failures = 0
            slot.status = "healthy"
            self._save_slot(slot)

    def record_cookie_export(self, worker_id: int) -> None:
        """Record that cookies were successfully exported for a worker."""
        with self._slot_lock(worker_id):
            slot = self.get_slot(worker_id)
            if slot is None:
                return
            slot.last_cookie_export_at = utcnow_iso()
            self._save_slot(slot)

    def record_failure(self, worker_id: int) -> None:
        """Record an authentication failure for a worker.

        After 3 consecutive failures the slot is marked expired.
        """
        with self._slot_lock(worker_id):
            slot = self.get_slot(worker_id)
            if slot is None:
                return
            slot.consecutive_failures += 1
            if slot.consecutive_failures >= 3:
                slot.status = "expired"
                logger.warning(
                    "Account slot %d marked expired after %d consecutive failures",
                    worker_id, slot.consecutive_failures,
                )
            self._save_slot(slot)

    def refresh_staleness(self) -> None:
        """Re-evaluate staleness for all slots based on cookie age.

        Call periodically (e.g. on server startup) to catch slots whose
        cookies have aged out since the last run.
        """
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        threshold = datetime.timedelta(days=self._stale_after_days)

        for slot in self.list_slots():
            if slot.status == "expired":
                continue  # already flagged, don't downgrade
            if not slot.has_cookies:
                slot.status = "expired"
                self._save_slot(slot)
                continue
            if not slot.last_cookie_export_at:
                # No export recorded — check file mtime as fallback
                try:
                    mtime = datetime.datetime.fromtimestamp(
                        slot.cookie_path.stat().st_mtime,
                        tz=datetime.timezone.utc,
                    )
                    if now - mtime > threshold:
                        slot.status = "stale"
                        self._save_slot(slot)
                except OSError:
                    pass
                continue
            try:
                last_export = datetime.datetime.fromisoformat(
                    slot.last_cookie_export_at.replace("Z", "+00:00")
                )
                if now - last_export > threshold:
                    slot.status = "stale"
                    self._save_slot(slot)
            except ValueError:
                pass

    # ------------------------------------------------------------------
    # Cookie management
    # ------------------------------------------------------------------

    def export_cookies_from_profile(self, worker_id: int) -> bool:
        """Copy the profile's cookies.json to the canonical slot location.

        This is a file-level operation — it copies whatever the browser last
        wrote to the profile directory into the slot's ``cookies.json``.
        Call after a successful session to keep the portable export fresh.

        Returns True if the copy succeeded.
        """
        with self._slot_lock(worker_id):
            slot = self.get_slot(worker_id)
            if slot is None:
                return False

            # The profile-relative cookie path (written by session_state)
            from linkedin_mcp_server.session_state import portable_cookie_path
            profile_cookie = portable_cookie_path(slot.profile_dir)

            if not profile_cookie.exists():
                logger.warning(
                    "Slot %d: profile cookie not found at %s", worker_id, profile_cookie
                )
                return False

            try:
                shutil.copy2(profile_cookie, slot.cookie_path)
                # Update metadata inside the same lock to avoid a race between
                # the file copy and the metadata write.
                slot.last_cookie_export_at = utcnow_iso()
                self._save_slot(slot)
                logger.debug("Slot %d: cookies exported to %s", worker_id, slot.cookie_path)
                return True
            except OSError as exc:
                logger.warning("Slot %d: cookie export failed: %s", worker_id, exc)
                return False

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------

    def summary(self) -> dict:
        """Return a serialisable summary of all slots for diagnostics."""
        slots = self.list_slots()
        return {
            "accounts_root": str(self._root),
            "total_slots": len(slots),
            "healthy": sum(1 for s in slots if s.status == "healthy"),
            "stale": sum(1 for s in slots if s.status == "stale"),
            "expired": sum(1 for s in slots if s.status == "expired"),
            "unknown": sum(1 for s in slots if s.status == "unknown"),
            "slots": [s.to_dict() for s in slots],
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_slot(self, idx: int, account_dir: Path) -> AccountSlot:
        """Load a slot from its registry.json, or create a default."""
        registry_path = account_dir / _REGISTRY_FILE
        data: dict = {}
        if registry_path.exists():
            try:
                data = json.loads(registry_path.read_text())
            except (OSError, json.JSONDecodeError):
                logger.warning("Could not read registry for slot %d", idx)

        slot = AccountSlot(
            slot=idx,
            account_dir=account_dir,
            created_at=data.get("created_at", ""),
            last_healthy_at=data.get("last_healthy_at", ""),
            last_cookie_export_at=data.get("last_cookie_export_at", ""),
            consecutive_failures=data.get("consecutive_failures", 0),
            status=data.get("status", "unknown"),
        )
        return slot

    def _save_slot(self, slot: AccountSlot) -> None:
        """Persist a slot's metadata to its registry.json."""
        payload = {
            "slot": slot.slot,
            "created_at": slot.created_at or utcnow_iso(),
            "last_healthy_at": slot.last_healthy_at,
            "last_cookie_export_at": slot.last_cookie_export_at,
            "consecutive_failures": slot.consecutive_failures,
            "status": slot.status,
        }
        try:
            secure_write_text(
                slot.registry_path,
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
            )
        except OSError as exc:
            logger.warning("Could not save registry for slot %d: %s", slot.slot, exc)


# ---------------------------------------------------------------------------
# Process-level singleton
# ---------------------------------------------------------------------------

_registry: AccountRegistry | None = None


def get_registry(accounts_root: Path | None = None) -> AccountRegistry:
    """Return the process-level registry, creating it on first call."""
    global _registry
    if _registry is None:
        _registry = AccountRegistry(accounts_root)
    return _registry


def reset_registry_for_testing() -> None:
    global _registry
    _registry = None
