"""Shared constants for the utils package."""

from __future__ import annotations

import os

# ----- Langfuse retry / tracing defaults -----

try:
    LANGFUSE_RETRIES: int = max(1, int(os.getenv("LANGFUSE_RETRIES", "3")))
except ValueError:
    LANGFUSE_RETRIES = 3

try:
    LANGFUSE_RETRY_DELAY: float = max(
        0.001, float(os.getenv("LANGFUSE_RETRY_DELAY", "0.5"))
    )
except ValueError:
    LANGFUSE_RETRY_DELAY = 0.5

LANGFUSE_TRANSIENT_KEYWORDS: frozenset[str] = frozenset(
    [
        "connectionerror",
        "timeouterror",
        "readtimeout",
        "connecttimeout",
        "httperror",
        "requestexception",
        "503",
        "502",
        "504",
        "429",
    ]
)
LANGFUSE_CONFIG_KEYWORDS: frozenset[str] = frozenset(
    [
        "authenticationerror",
        "unauthorized",
        "401",
        "403",
        "invalid api key",
        "missing api key",
    ]
)
