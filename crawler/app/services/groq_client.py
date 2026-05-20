"""
services/groq_client.py  — EnterpriseCrawler v5.0
==================================================
Shared AsyncClient + exponential backoff retry for 429/500.
TPM limit: 8000 — sequential calls with rate-aware delay.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from app.core.config import settings
from app.core.logger import get_logger

log = get_logger("GroqClient")

_client: httpx.AsyncClient | None = None
_client_2: httpx.AsyncClient | None = None  # second key for blog_bn


def _get_client(use_second_key: bool = False) -> httpx.AsyncClient:
    global _client, _client_2
    api_key = (settings.GROQ_API_KEY_2 or settings.GROQ_API_KEY) \
              if use_second_key else settings.GROQ_API_KEY

    if use_second_key:
        if _client_2 is None or _client_2.is_closed:
            _client_2 = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5, read=60, write=10, pool=5),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {api_key}"},
            )
        return _client_2
    else:
        if _client is None or _client.is_closed:
            _client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5, read=60, write=10, pool=5),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {api_key}"},
            )
        return _client


async def chat(
    system: str,
    user: str,
    *,
    max_tokens: int      = 1024,
    temperature: float   = 0.4,
    json_mode: bool      = False,
    use_second_key: bool = False,
    model: str | None    = None,
) -> str:
    payload: dict[str, Any] = {
        "model":       model or settings.GROQ_MODEL,
        "max_tokens":  max_tokens,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    delays = [5, 10, 20]
    last_exc: Exception | None = None

    for attempt, delay in enumerate(delays + [None], 1):
        try:
            resp = await _get_client(use_second_key).post(
                f"{settings.GROQ_BASE_URL}/chat/completions",
                json=payload,
            )

            # 429 rate limit — wait and retry
            if resp.status_code == 429:
                wait = delay if delay else 30
                log.warning(f"Rate limit hit (attempt {attempt}) — waiting {wait}s")
                await asyncio.sleep(wait)
                continue

            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
            u    = data.get("usage", {})
            log.info(
                f"Groq ▸ prompt={u.get('prompt_tokens','?')} "
                f"+ completion={u.get('completion_tokens','?')} "
                f"= total={u.get('total_tokens','?')} tokens"
            )
            return text

        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                wait = delay if delay else 30
                log.warning(f"Rate limit hit (attempt {attempt}) — waiting {wait}s")
                await asyncio.sleep(wait)
                last_exc = exc
                continue
            raise RuntimeError(
                f"Groq HTTP {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except Exception as exc:
            raise RuntimeError(f"Groq call failed: {exc}") from exc

    raise RuntimeError(f"Groq rate limit — all retries exhausted: {last_exc}")


async def chat_json(system: str, user: str, **kwargs) -> dict:
    raw   = await chat(system, user, json_mode=True, **kwargs)
    clean = raw.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Failed to parse Groq JSON: {exc}\nRaw: {raw[:300]}"
        ) from exc
