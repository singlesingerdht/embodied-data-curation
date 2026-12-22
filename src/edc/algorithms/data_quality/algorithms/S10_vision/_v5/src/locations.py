"""No process-wide path map, historical caches or environment configuration."""

from contextvars import ContextVar
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
workdir = ContextVar("s10_workdir")
locate = Path


def cache_roots():
    return [workdir.get() / "cache"]
