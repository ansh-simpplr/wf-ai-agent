"""
TOON (Token-Oriented Object Notation) encoding utilities.

Provides helpers that convert Python data structures to TOON format
for token-efficient LLM prompts. Uses the ``toons`` library (Rust-based,
TOON Spec v3.0 compliant).

Typical usage in an agent::

    from utils.toon_format import to_toon, json_to_toon

    # Convert a Python dict/list to TOON
    toon_str = to_toon({"users": [{"id": 1, "name": "Alice"}]})

    # Convert a JSON string to TOON
    toon_str = json_to_toon('{"key": "value"}')

See https://toonformat.dev for the spec and benchmarks.
"""

from __future__ import annotations

import json
import logging
from typing import Any

try:
    import toons
except ImportError:  # Allows JSON-only mode when TOON dependency is unavailable.
    toons = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def to_toon(data: Any) -> str:
    """Encode a Python object (dict, list, primitives) to a TOON string.

    Handles the same types as ``json.dumps``: dicts, lists, strings,
    numbers, booleans, and ``None``.

    Raises ``TypeError`` if *data* contains non-serializable types.
    """
    return toons.dumps(data)


def from_toon(text: str) -> Any:
    """Decode a TOON string back to a Python object.

    Returns dicts, lists, strings, numbers, booleans, or ``None``.
    Raises ``ValueError`` on malformed TOON input.
    """
    return toons.loads(text)


def json_to_toon(json_str: str) -> str:
    """Convert a JSON string to TOON format.

    Parses the JSON, then re-encodes as TOON. Useful when you have
    serialized data (e.g. from an API response) that needs to be
    compacted before being passed into an LLM prompt.
    """
    data = json.loads(json_str)
    return toons.dumps(data)


def toon_to_json(toon_str: str, *, indent: int | None = None) -> str:
    """Convert a TOON string back to JSON.

    Useful for round-trip validation or when downstream code expects JSON.
    """
    data = toons.loads(toon_str)
    return json.dumps(data, indent=indent, ensure_ascii=False)


def encode_for_llm(
    data: Any,
    *,
    use_toon: bool = False,
    fallback_to_json: bool = True,
) -> str:
    """Encode data for LLM consumption, preferring TOON for token efficiency.

    Parameters
    ----------
    data:
        Python object to encode.
    use_toon:
        When ``True``, encode as TOON. When ``False`` (default), encode
        as JSON for backwards compatibility.
    fallback_to_json:
        When ``True`` (default), silently fall back to JSON if TOON encoding
        fails.  When ``False``, let the exception propagate.

    Returns
    -------
    str
        TOON-encoded string (or JSON as fallback).
    """
    if not use_toon:
        return json.dumps(data, ensure_ascii=False)

    try:
        return toons.dumps(data)
    except Exception:
        if fallback_to_json:
            logger.debug("toon_encode_fallback", exc_info=True)
            return json.dumps(data, ensure_ascii=False)
        raise


def toon_wrap(data: Any, label: str | None = None) -> str:
    """Encode data as TOON and wrap in a fenced code block for LLM prompts.

    Produces output like::

        ```toon
        users[2]{id,name}:
          1,Alice
          2,Bob
        ```

    When *label* is provided it is prepended as a heading::

        ## User Data
        ```toon
        ...
        ```
    """
    encoded = to_toon(data)
    block = f"```toon\n{encoded}\n```"
    if label:
        return f"## {label}\n{block}"
    return block
