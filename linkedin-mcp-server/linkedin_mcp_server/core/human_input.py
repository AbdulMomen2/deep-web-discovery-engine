"""Human-like mouse movement and keyboard typing via Playwright's CDP input API.

All behaviour is implemented in pure Python/math — no external libraries.
Every call produces a different result due to seeded randomness.

Mouse model
-----------
Uses a cubic Bézier curve with two randomised control points to generate a
curved path between any two screen coordinates.  On top of the curve:

  * Per-point Gaussian noise (sub-pixel jitter) — simulates hand tremor.
  * Variable speed via a non-uniform time distribution (slow start, fast
    middle, slow end — matching Fitts's Law acceleration profile).
  * Occasional micro-corrections: the cursor overshoots the target slightly
    then corrects back, exactly as humans do when clicking precisely.
  * Random pre-click hover pause before the actual click fires.
  * Idle micro-drift: between actions the cursor drifts slightly, as a real
    hand resting on a mouse would.
  * Neutral parking: occasionally the cursor visits a random "reading" area
    before moving to the real target.

Mouse position tracking
-----------------------
The last known cursor position is stored entirely in Python module-level
state (_mouse_x, _mouse_y).  Nothing is written to the browser's window
object, which would be a detectable fingerprint.

Keyboard model
--------------
Types character-by-character through ``page.keyboard.type`` with per-key
delays derived from:

  * A QWERTY distance matrix — keys far apart take longer to reach.
  * Gaussian jitter on every inter-key interval.
  * Burst typing: humans speed up mid-word and slow at word boundaries.
  * Occasional typo + backspace correction (configurable rate, default 3 %).
  * Occasionally the typo is NOT corrected (lazy human, ~15 % of typos).
  * Longer pauses after punctuation and at sentence boundaries.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from patchright.async_api import Locator, Page
    from linkedin_mcp_server.worker import MouseState
    from linkedin_mcp_server.timing import TimingProfile

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level mouse position state (Python-side only — never written to DOM)
#
# This is the FALLBACK state used when no per-worker MouseState is supplied.
# In single-worker / legacy mode this is fine.  In multi-worker mode every
# call should pass the worker's own MouseState so workers never share state.
# ---------------------------------------------------------------------------

_mouse_x: float = random.gauss(640.0, 30.0)
_mouse_y: float = random.gauss(360.0, 20.0)


def get_mouse_position(mouse_state: "MouseState | None" = None) -> tuple[float, float]:
    """Return the last known (x, y) cursor position.

    If *mouse_state* is provided (per-worker state), its position is returned.
    Otherwise falls back to the module-level singleton (single-worker mode).
    """
    if mouse_state is not None:
        return mouse_state.position()
    return _mouse_x, _mouse_y


def _set_mouse_position(
    x: float, y: float, mouse_state: "MouseState | None" = None
) -> None:
    """Persist the cursor position after a move.

    Updates *mouse_state* when provided, otherwise updates the module-level
    singleton.  Never writes to the browser DOM.
    """
    if mouse_state is not None:
        mouse_state.update(x, y)
        return
    global _mouse_x, _mouse_y
    _mouse_x = x
    _mouse_y = y


def _scaled_sleep(duration: float, profile: "TimingProfile | None" = None) -> float:
    """Scale a sleep duration by the timing profile's multiplier.

    Returns the scaled duration (for logging/debugging).  The actual sleep
    is performed by the caller.
    """
    if profile is None:
        return duration
    from linkedin_mcp_server.timing import get_delay_multiplier
    return duration * get_delay_multiplier(profile)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _gauss_clamp(mean: float, std: float, lo: float, hi: float) -> float:
    """Gaussian sample clamped to [lo, hi]."""
    return max(lo, min(hi, random.gauss(mean, std)))


# ---------------------------------------------------------------------------
# Mouse movement
# ---------------------------------------------------------------------------

_VIEWPORT_W = 1280
_VIEWPORT_H = 720


def _cubic_bezier_point(
    t: float,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
) -> tuple[float, float]:
    """Evaluate a cubic Bézier curve at parameter t ∈ [0, 1]."""
    mt = 1.0 - t
    x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
    y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
    return x, y


def _ease_in_out_cubic(t: float) -> float:
    """Smooth-step easing: slow start, fast middle, slow end (Fitts's Law)."""
    if t < 0.5:
        return 4.0 * t * t * t
    p = 2.0 * t - 2.0
    return 1.0 + 0.5 * p * p * p


def _generate_mouse_path(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    steps: int,
    noise_std: float,
    overshoot_chance: float,
) -> list[tuple[float, float]]:
    """Generate a list of (x, y) waypoints from (x0,y0) to (x1,y1).

    The path follows a cubic Bézier curve with randomised control points,
    per-point Gaussian noise, and an optional overshoot-then-correct tail.
    """
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)

    # Control points: offset perpendicular to the straight line by a random
    # fraction of the distance — creates natural curve, not a straight line.
    perp_x = -dy / (dist + 1e-9)
    perp_y = dx / (dist + 1e-9)

    cp1_offset = _gauss_clamp(0.0, dist * 0.25, -dist * 0.5, dist * 0.5)
    cp2_offset = _gauss_clamp(0.0, dist * 0.25, -dist * 0.5, dist * 0.5)

    cp1: tuple[float, float] = (
        x0 + dx * _gauss_clamp(0.25, 0.08, 0.1, 0.45) + perp_x * cp1_offset,
        y0 + dy * _gauss_clamp(0.25, 0.08, 0.1, 0.45) + perp_y * cp1_offset,
    )
    cp2: tuple[float, float] = (
        x0 + dx * _gauss_clamp(0.75, 0.08, 0.55, 0.9) + perp_x * cp2_offset,
        y0 + dy * _gauss_clamp(0.75, 0.08, 0.55, 0.9) + perp_y * cp2_offset,
    )

    p0: tuple[float, float] = (x0, y0)
    p3: tuple[float, float] = (x1, y1)

    # Overshoot: extend slightly past the target, then snap back
    if random.random() < overshoot_chance:
        overshoot_dist = _gauss_clamp(0.0, dist * 0.04, 0.0, dist * 0.08)
        norm = dist + 1e-9
        p3 = (
            x1 + (dx / norm) * overshoot_dist,
            y1 + (dy / norm) * overshoot_dist,
        )

    path: list[tuple[float, float]] = []
    for i in range(steps + 1):
        # Non-uniform t distribution: more points near start/end (slow),
        # fewer in the middle (fast) — matches human acceleration profile.
        raw_t = i / steps
        t = _ease_in_out_cubic(raw_t)
        bx, by = _cubic_bezier_point(t, p0, cp1, cp2, p3)

        # Sub-pixel hand-tremor noise
        bx += random.gauss(0.0, noise_std)
        by += random.gauss(0.0, noise_std)

        path.append((round(bx, 1), round(by, 1)))

    # If we overshot, append a correction back to the real target
    if p3 != (x1, y1):
        path.append((x1, y1))

    return path


async def _idle_micro_drift(
    page: "Page",
    duration_s: float,
    mouse_state: "MouseState | None" = None,
    profile: "TimingProfile | None" = None,
) -> None:
    """Simulate the tiny random drift of a hand resting on a mouse.

    Args:
        page:        Playwright Page object.
        duration_s:  How long to drift for (seconds) at STEALTH speed.
                     Scaled down by *profile* in faster modes.
        mouse_state: Per-worker mouse state.
        profile:     Timing profile — scales the drift duration.
                     FAST mode skips drift entirely.
    """
    from linkedin_mcp_server.timing import micro_drift_enabled
    if profile is not None and not micro_drift_enabled(profile):
        return  # FAST mode — skip drift entirely

    scaled = _scaled_sleep(duration_s, profile)
    if scaled < 0.10:
        return

    cx, cy = get_mouse_position(mouse_state)
    num_drifts = random.randint(1, max(1, int(scaled / 0.4)))

    for _ in range(num_drifts):
        dx = random.gauss(0.0, 2.5)
        dy = random.gauss(0.0, 2.0)
        nx = max(0.0, min(float(_VIEWPORT_W), cx + dx))
        ny = max(0.0, min(float(_VIEWPORT_H), cy + dy))

        await page.mouse.move(nx, ny)
        cx, cy = nx, ny

        drift_pause = scaled / num_drifts * _gauss_clamp(1.0, 0.25, 0.5, 1.8)
        await asyncio.sleep(drift_pause)

    _set_mouse_position(cx, cy, mouse_state)


async def _park_mouse_at_neutral(
    page: "Page",
    mouse_state: "MouseState | None" = None,
    profile: "TimingProfile | None" = None,
) -> None:
    """Move the cursor to a random 'reading' area before the real target.

    Args:
        page:        Playwright Page object.
        mouse_state: Per-worker mouse state.
        profile:     Timing profile — controls park probability and pause duration.
    """
    nx = _gauss_clamp(_VIEWPORT_W * 0.5, _VIEWPORT_W * 0.18, _VIEWPORT_W * 0.15, _VIEWPORT_W * 0.85)
    ny = _gauss_clamp(_VIEWPORT_H * 0.45, _VIEWPORT_H * 0.18, _VIEWPORT_H * 0.20, _VIEWPORT_H * 0.75)

    start_x, start_y = get_mouse_position(mouse_state)
    dist = math.hypot(nx - start_x, ny - start_y)
    steps = max(6, min(40, int(dist / 15)))
    total_ms = _gauss_clamp(300 + dist * 0.5, 80, 180.0, 900.0)
    step_delay = _scaled_sleep(total_ms / steps / 1000.0, profile)

    path = _generate_mouse_path(
        start_x, start_y, nx, ny,
        steps=steps,
        noise_std=_gauss_clamp(0.7, 0.2, 0.2, 1.8),
        overshoot_chance=0.15,
    )
    for px, py in path:
        await page.mouse.move(px, py)
        await asyncio.sleep(step_delay * _gauss_clamp(1.0, 0.3, 0.4, 2.0))

    _set_mouse_position(nx, ny, mouse_state)

    # Pause as if reading — scaled by profile
    read_pause = _scaled_sleep(_gauss_clamp(0.55, 0.20, 0.20, 1.40), profile)
    await asyncio.sleep(read_pause)

    # Occasionally add a micro-drift while "reading"
    if random.random() < 0.40:
        await _idle_micro_drift(
            page,
            _gauss_clamp(0.4, 0.15, 0.15, 0.90),
            mouse_state,
            profile,
        )


async def human_move_and_click(
    page: "Page",
    locator: "Locator",
    *,
    button: str = "left",
    timeout: int = 5000,
    mouse_state: "MouseState | None" = None,
    profile: "TimingProfile | None" = None,
) -> None:
    """Move the mouse along a human-like curved path to *locator* then click.

    Args:
        page:        Playwright Page object.
        locator:     Target element locator.
        button:      Mouse button — "left" (default), "right", or "middle".
        timeout:     Milliseconds to wait for the element to be visible.
        mouse_state: Per-worker mouse state.
        profile:     Timing profile — scales all delays and controls neutral
                     parking probability.  Pass ``worker.timing`` in pool mode.
    """
    try:
        await locator.scroll_into_view_if_needed(timeout=timeout)
        box = await locator.bounding_box(timeout=timeout)
    except Exception:
        box = None

    if not isinstance(box, dict) or not isinstance(box.get("x"), (int, float)):
        logger.debug("human_move_and_click: no bounding box, falling back to .click()")
        await locator.click(timeout=timeout)
        return

    target_x = box["x"] + _gauss_clamp(
        box["width"] / 2, box["width"] / 6, box["width"] * 0.15, box["width"] * 0.85
    )
    target_y = box["y"] + _gauss_clamp(
        box["height"] / 2, box["height"] / 6, box["height"] * 0.15, box["height"] * 0.85
    )

    # Neutral parking — probability controlled by profile
    from linkedin_mcp_server.timing import neutral_park_chance
    park_prob = neutral_park_chance(profile) if profile is not None else 0.20
    if random.random() < park_prob:
        await _park_mouse_at_neutral(page, mouse_state, profile)

    start_x, start_y = get_mouse_position(mouse_state)
    dist = math.hypot(target_x - start_x, target_y - start_y)

    steps = max(8, min(60, int(dist / 12)))
    total_ms = _gauss_clamp(
        200 + dist * 0.6, 80,
        max(150.0, dist * 0.3),
        min(1200.0, dist * 1.2 + 300),
    )
    step_delay = _scaled_sleep(total_ms / steps / 1000.0, profile)

    noise_std = _gauss_clamp(0.6, 0.2, 0.1, 1.5)
    overshoot_chance = 0.35

    path = _generate_mouse_path(
        start_x, start_y, target_x, target_y,
        steps=steps,
        noise_std=noise_std,
        overshoot_chance=overshoot_chance,
    )

    for px, py in path:
        await page.mouse.move(px, py)
        await asyncio.sleep(step_delay * _gauss_clamp(1.0, 0.3, 0.4, 2.0))

    _set_mouse_position(target_x, target_y, mouse_state)

    # Pre-click hover pause
    await asyncio.sleep(_scaled_sleep(_gauss_clamp(0.08, 0.04, 0.02, 0.22), profile))

    await page.mouse.click(target_x, target_y, button=button)

    # Post-click pause
    await asyncio.sleep(_scaled_sleep(_gauss_clamp(0.12, 0.05, 0.04, 0.30), profile))


# ---------------------------------------------------------------------------
# Keyboard typing
# ---------------------------------------------------------------------------

# QWERTY physical key positions as (col, row) on a standard keyboard grid.
# Used to compute inter-key travel distance → typing delay.
_KEY_POS: dict[str, tuple[float, float]] = {
    # Row 0 — number row
    "`": (0, 0), "1": (1, 0), "2": (2, 0), "3": (3, 0), "4": (4, 0),
    "5": (5, 0), "6": (6, 0), "7": (7, 0), "8": (8, 0), "9": (9, 0),
    "0": (10, 0), "-": (11, 0), "=": (12, 0),
    # Row 1 — QWERTY
    "q": (1.5, 1), "w": (2.5, 1), "e": (3.5, 1), "r": (4.5, 1), "t": (5.5, 1),
    "y": (6.5, 1), "u": (7.5, 1), "i": (8.5, 1), "o": (9.5, 1), "p": (10.5, 1),
    "[": (11.5, 1), "]": (12.5, 1), "\\": (13.5, 1),
    # Row 2 — ASDF
    "a": (1.75, 2), "s": (2.75, 2), "d": (3.75, 2), "f": (4.75, 2), "g": (5.75, 2),
    "h": (6.75, 2), "j": (7.75, 2), "k": (8.75, 2), "l": (9.75, 2),
    ";": (10.75, 2), "'": (11.75, 2),
    # Row 3 — ZXCV
    "z": (2.25, 3), "x": (3.25, 3), "c": (4.25, 3), "v": (5.25, 3), "b": (6.25, 3),
    "n": (7.25, 3), "m": (8.25, 3), ",": (9.25, 3), ".": (10.25, 3), "/": (11.25, 3),
    # Space bar — wide, centred
    " ": (6.0, 4),
}

# Base inter-key delay (seconds) for adjacent keys at 100 % speed
_BASE_DELAY_S = 0.08

# Multiplier applied to delay when the previous key was on the same hand
# (slightly faster — one hand doesn't have to wait for the other)
_SAME_HAND_FACTOR = 0.88

# Keys typed with the left hand on QWERTY
_LEFT_HAND_KEYS = set("qwertasdfgzxcvb12345`~!@#$%")


def _key_distance(a: str, b: str) -> float:
    """Euclidean distance between two keys on the QWERTY layout grid."""
    pa = _KEY_POS.get(a.lower(), (6.0, 2.0))
    pb = _KEY_POS.get(b.lower(), (6.0, 2.0))
    return math.hypot(pa[0] - pb[0], pa[1] - pb[1])


def _inter_key_delay(prev: str, curr: str, *, speed_factor: float) -> float:
    """Compute a randomised delay (seconds) between two consecutive keystrokes.

    Factors:
    - Physical distance between keys on the keyboard.
    - Same-hand vs alternating-hand bonus.
    - Gaussian jitter (±30 % of the base delay).
    - Caller-supplied speed_factor (1.0 = normal, >1 = faster).
    """
    dist = _key_distance(prev, curr)
    # Distance 0 (same key repeated) → base delay; distance 5 → ~2× base
    dist_factor = 1.0 + dist * 0.18

    same_hand = (prev.lower() in _LEFT_HAND_KEYS) == (curr.lower() in _LEFT_HAND_KEYS)
    hand_factor = _SAME_HAND_FACTOR if same_hand else 1.0

    base = _BASE_DELAY_S * dist_factor * hand_factor / max(speed_factor, 0.1)
    jitter = random.gauss(0.0, base * 0.30)
    return max(0.015, base + jitter)


def _is_sentence_boundary(text: str, idx: int) -> bool:
    """Return True if position idx is just after a sentence-ending punctuation."""
    if idx == 0:
        return False
    ch = text[idx - 1]
    return ch in ".!?" and (idx >= len(text) or text[idx] == " ")


def _is_word_boundary(text: str, idx: int) -> bool:
    """Return True if position idx is the start of a new word."""
    if idx == 0:
        return False
    return text[idx - 1] == " " and idx < len(text) and text[idx] != " "


# Nearby-key map for realistic typo generation (keys adjacent on QWERTY)
_NEARBY_KEYS: dict[str, str] = {
    "a": "sqwz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujnb", "i": "ujko", "j": "huikmn",
    "k": "jiolm", "l": "kop;", "m": "njk,", "n": "bhjm", "o": "iklp",
    "p": "ol;[", "q": "wa", "r": "edft", "s": "qweadzx", "t": "rfgy",
    "u": "yhji", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu",
    "z": "asx",
}

# Probability that a typo is left uncorrected (lazy/fast human)
_TYPO_SKIP_CORRECTION_RATE = 0.15


async def human_type(
    page: "Page",
    text: str,
    *,
    speed_factor: float = 1.0,
    typo_rate: float = 0.03,
    profile: "TimingProfile | None" = None,
) -> None:
    """Type *text* with human-like per-character timing and occasional typos.

    Args:
        page:         Playwright Page object.
        text:         The string to type.
        speed_factor: 1.0 = normal speed. 2.0 = twice as fast.
        typo_rate:    Base probability of a typo per character.  Scaled down
                      by *profile* in BALANCED/FAST modes.
        profile:      Timing profile — scales all inter-key delays and the
                      effective typo rate.
    """
    if not text:
        return

    from linkedin_mcp_server.timing import effective_typo_rate, get_delay_multiplier
    actual_typo_rate = (
        effective_typo_rate(typo_rate, profile) if profile is not None else typo_rate
    )
    delay_mult = get_delay_multiplier(profile) if profile is not None else 1.0

    burst_speed = speed_factor

    prev_char = " "

    for idx, char in enumerate(text):
        # --- Burst speed modulation ---
        if _is_sentence_boundary(text, idx):
            burst_speed = speed_factor * _gauss_clamp(0.55, 0.1, 0.35, 0.75)
        elif _is_word_boundary(text, idx):
            burst_speed = speed_factor * _gauss_clamp(0.80, 0.1, 0.55, 1.0)
        else:
            burst_speed = min(
                speed_factor * 1.15,
                burst_speed * _gauss_clamp(1.06, 0.02, 1.0, 1.15),
            )

        # --- Typo injection ---
        if (
            actual_typo_rate > 0
            and char.lower() in _NEARBY_KEYS
            and random.random() < actual_typo_rate
        ):
            nearby = _NEARBY_KEYS[char.lower()]
            wrong_char = random.choice(nearby)

            await page.keyboard.type(wrong_char)
            await asyncio.sleep(
                _inter_key_delay(prev_char, wrong_char, speed_factor=burst_speed) * delay_mult
            )

            if random.random() >= _TYPO_SKIP_CORRECTION_RATE:
                await asyncio.sleep(
                    _gauss_clamp(0.18, 0.06, 0.08, 0.40) * delay_mult
                )
                await page.keyboard.press("Backspace")
                await asyncio.sleep(
                    _gauss_clamp(0.10, 0.04, 0.04, 0.22) * delay_mult
                )
                prev_char = wrong_char
            else:
                prev_char = wrong_char
                continue

        # --- Type the actual character ---
        await page.keyboard.type(char)

        delay = _inter_key_delay(prev_char, char, speed_factor=burst_speed) * delay_mult

        if char in ".,;:!?":
            delay += _gauss_clamp(0.12, 0.05, 0.04, 0.30) * delay_mult
        if _is_sentence_boundary(text, idx + 1):
            delay += _gauss_clamp(0.20, 0.08, 0.08, 0.50) * delay_mult

        await asyncio.sleep(delay)
        prev_char = char
