"""Token estimation utilities with optional tiktoken acceleration."""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from typing import Any

from toolpreflight.models import TokenBreakdown, ToolSpec

_TOKEN_CHUNK_RE = re.compile(r"[A-Za-z]+|[0-9]+|[^\sA-Za-z0-9]|\s+")


@lru_cache(maxsize=1)
def _get_tiktoken_encoder() -> Any | None:
    """Return a cached cl100k_base / o200k_base encoder if tiktoken is installed."""
    try:
        import tiktoken  # type: ignore[import-not-found]
    except ImportError:
        return None
    for encoding_name in ("o200k_base", "cl100k_base"):
        try:
            return tiktoken.get_encoding(encoding_name)
        except Exception:
            continue
    return None


def estimate_tokens(text: str) -> tuple[int, str]:
    """Estimate token count for a string, using tiktoken when available."""
    if not text:
        return 0, "tiktoken" if _get_tiktoken_encoder() else "heuristic"

    enc = _get_tiktoken_encoder()
    if enc is not None:
        return len(enc.encode(text)), "tiktoken"

    # Heuristic tuned for JSON schemas and snake_case/camelCase identifiers:
    # long alphabetic words split roughly every 4.2 chars, punctuation/whitespace
    # groups roughly 1 token per 2 punctuation/space chunks.
    chunks = _TOKEN_CHUNK_RE.findall(text)
    total = 0.0
    for chunk in chunks:
        if chunk.isspace():
            total += 0.35
        elif chunk.isalpha():
            total += max(1.0, len(chunk) / 4.2)
        elif chunk.isdigit():
            total += max(1.0, len(chunk) / 3.0)
        else:
            total += 0.75
    return max(1, math.ceil(total)), "heuristic"


def measure_tool_tokens(tool: ToolSpec) -> TokenBreakdown:
    """Compute token breakdown for a single ToolSpec."""
    name_tokens, tok_name = estimate_tokens(tool.name)
    desc_tokens, _ = estimate_tokens(tool.description)
    schema_json = json.dumps(tool.input_schema, separators=(",", ":"), sort_keys=True)
    schema_tokens, _ = estimate_tokens(schema_json)
    # Small structural wrapper overhead per tool declaration in provider payloads
    wrapper_overhead = 8
    total = name_tokens + desc_tokens + schema_tokens + wrapper_overhead
    return TokenBreakdown(
        tool_name=tool.name,
        name_tokens=name_tokens,
        description_tokens=desc_tokens,
        schema_tokens=schema_tokens,
        total_tokens=total,
        tokenizer=tok_name,
    )
