"""Thin Anthropic Messages API client (works with api.anthropic.com or any
compatible gateway via ANTHROPIC_BASE_URL, e.g. AeroLink).

Config via environment (no keys in code):
    ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY   — credential (required to use LLM)
    ANTHROPIC_BASE_URL                          — default https://api.anthropic.com
    VERA_COMPOSER_MODEL                         — default claude-sonnet-4-6

`available()` lets callers cheaply decide whether to use the LLM path or fall
back to the deterministic template. `complete()` is synchronous and hard-bounded
by `timeout` so a slow gateway can never blow the tick budget — the caller
catches any exception and falls back.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

# Haiku is the default: fastest model, keeps single-compose latency safely under
# the simulator's 15s /v1/tick budget. Override with VERA_COMPOSER_MODEL (e.g.
# claude-sonnet-4-6) when running against the real 30s judge and quality > speed.
DEFAULT_MODEL = os.environ.get("VERA_COMPOSER_MODEL", "claude-haiku-4-5-20251001")


def _base() -> str:
    return os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")


def _token() -> str | None:
    # Read at call time so a credential set after import is still picked up.
    return os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")


def available() -> bool:
    return bool(_token())


def complete(prompt: str, system: str, *, model: str = DEFAULT_MODEL,
             max_tokens: int = 380, timeout: float = 20.0) -> str:
    """Return the model's text output. Raises on any transport/HTTP error so
    the caller can fall back. temperature=0 for determinism (brief requires it)."""
    token = _token()
    if not token:
        raise RuntimeError("no Anthropic credential in environment")

    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "temperature": 0,
        "system": system,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "anthropic-version": "2023-06-01",
        "x-api-key": token,
        "Authorization": f"Bearer {token}",  # some gateways expect bearer
    }
    url = f"{_base()}/v1/messages"

    last_exc: Exception | None = None
    for attempt in range(2):  # one retry absorbs intermittent gateway 401/5xx
        req = urllib.request.Request(url, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data.get("content", [])
            return "".join(p.get("text", "") for p in parts if p.get("type") == "text")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (401, 429, 500, 502, 503) and attempt == 0:
                continue
            raise
    raise last_exc  # pragma: no cover
