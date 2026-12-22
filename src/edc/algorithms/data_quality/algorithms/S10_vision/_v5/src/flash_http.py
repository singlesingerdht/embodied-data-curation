"""Serial, resumable Chat Completions transport. Only validated fields enter receipts."""

import os
import time
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

BASE_URL = "https://api.morouter.com/v1"
MODEL = "qwen3.8-flash"


class Stop(Exception):
    """Safe diagnostic for display and archival. Never wrap a provider response."""


def now():
    return datetime.now(timezone.utc).isoformat()


def config():
    for name, value in [("S10_BACKEND", "api"), ("S10_API_MODEL", MODEL), ("S10_API_BASE_URL", BASE_URL)]:
        if os.getenv(name, value) != value:
            raise Stop("unsupported " + name)
    key = os.environ.get("S10_API_KEY", "")
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise Stop("S10_API_KEY unavailable")
    return key


def retry_delay(headers, attempt):
    value = headers.get("Retry-After", "")
    try:
        delay = int(value)
    except ValueError:
        try:
            delay = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            delay = 0
    return max(2 ** min(attempt, 5), delay)


def number(v, integer=True):
    if type(v) in ((int,) if integer else (int, float)) and v >= 0 and math.isfinite(v):
        return v


def usage(data):
    u = data.get("usage")
    u = u if isinstance(u, dict) else {}
    details = u.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    cost = number(u.get("cost", data.get("cost")), False)
    currency = u.get("currency", data.get("currency"))
    return dict(
        prompt=number(u.get("prompt_tokens")),
        completion=number(u.get("completion_tokens")),
        total=number(u.get("total_tokens")),
        cached=number(u.get("cached_tokens", cached)),
        cost=cost,
        currency=currency if currency in ("CNY", "USD", "RMB", "EUR") else None,
    )
