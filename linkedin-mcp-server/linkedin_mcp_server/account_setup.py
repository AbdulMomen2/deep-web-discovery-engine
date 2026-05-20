"""CLI helper for provisioning LinkedIn account slots in the worker pool.

Usage
-----
Add a new account interactively::

    uv run -m linkedin_mcp_server --add-account

This opens a browser window, lets you log in, then saves the profile and
cookies under::

    ~/.linkedin-mcp/accounts/account-N/
        profile/        ← persistent browser profile
        cookies.json    ← portable auth export

Where N is the next available slot index.

The pool auto-discovers all ``account-N`` directories on startup, so no
further configuration is needed after running this command.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from linkedin_mcp_server.bootstrap import ensure_browser_installed
from linkedin_mcp_server.common_utils import secure_mkdir
from linkedin_mcp_server.pool import _DEFAULT_ACCOUNTS_ROOT, _ACCOUNT_DIR_PREFIX
from linkedin_mcp_server.session_state import portable_cookie_path
from linkedin_mcp_server.setup import interactive_login

logger = logging.getLogger(__name__)


def _next_slot(accounts_root: Path) -> int:
    """Return the next available account slot index."""
    if not accounts_root.exists():
        return 0
    existing = [
        d for d in accounts_root.iterdir()
        if d.is_dir() and d.name.startswith(_ACCOUNT_DIR_PREFIX)
    ]
    if not existing:
        return 0
    indices = []
    for d in existing:
        try:
            indices.append(int(d.name[len(_ACCOUNT_DIR_PREFIX):]))
        except ValueError:
            pass
    return max(indices) + 1 if indices else 0


async def add_account(accounts_root: Path | None = None) -> bool:
    """Interactively add a new LinkedIn account to the pool.

    Opens a browser window for login, then saves the profile and cookies
    to the next available account slot.

    Returns:
        True if the account was added successfully, False otherwise.
    """
    root = accounts_root or _DEFAULT_ACCOUNTS_ROOT
    slot = _next_slot(root)
    account_dir = root / f"{_ACCOUNT_DIR_PREFIX}{slot}"
    profile_dir = account_dir / "profile"
    cookie_path = account_dir / "cookies.json"

    print(f"\n  Adding LinkedIn account to slot {slot}")
    print(f"  Profile directory: {profile_dir}")
    print(f"  Cookies path:      {cookie_path}\n")

    secure_mkdir(profile_dir)

    # interactive_login expects the profile dir and writes cookies.json
    # to the portable_cookie_path relative to the profile's parent.
    # We pass profile_dir directly so it lands in account_dir/cookies.json.
    success = await interactive_login(profile_dir, warm_up=True)

    if not success:
        print(f"\n  ❌ Login was not completed for slot {slot}.")
        return False

    # Export portable cookies so the worker can import them on startup
    # (interactive_login already does this via write_source_state, but we
    # verify the file exists as a sanity check)
    expected_cookie = portable_cookie_path(profile_dir)
    if not expected_cookie.exists():
        print(f"\n  ❌ Cookie export not found at {expected_cookie}.")
        return False

    # Symlink or copy to the canonical account-N/cookies.json location
    if expected_cookie != cookie_path:
        import shutil
        shutil.copy2(expected_cookie, cookie_path)

    print(f"\n  ✅ Account {slot} added successfully.")
    print(f"     Restart the server to include this account in the pool.\n")
    return True


def run_add_account() -> None:
    """Synchronous entry point for the --add-account CLI flag."""
    ensure_browser_installed()
    success = asyncio.run(add_account())
    raise SystemExit(0 if success else 1)
