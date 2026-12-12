#!/usr/bin/env python3
"""Validate that visual scene narration is an exact, ordered partition of the script."""

import re
from typing import Any

_TOKEN_RE = re.compile(r"\b[\wÀ-ÿ'-]+\b", flags=re.UNICODE)


def _tokens(value: Any) -> list[str]:
    return [token.casefold() for token in _TOKEN_RE.findall(str(value or ""))]


def retain_source_ordered_scenes(
    script: str,
    scenes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, bool]:
    """Keep script-backed scene segments and discard only trailing filler scenes.

    Returns (retained_scenes, trailing_scenes_dropped, valid). A mismatch before
    the complete script has been consumed invalidates the whole AI segmentation;
    callers should then use a deterministic source-only fallback.
    """
    script_tokens = _tokens(script)
    if not script_tokens or not isinstance(scenes, list):
        return [], 0, False

    retained: list[dict[str, Any]] = []
    cursor = 0
    dropped = 0

    for scene in scenes:
        if not isinstance(scene, dict):
            return [], 0, False

        segment_tokens = _tokens(scene.get("segment", ""))
        if cursor == len(script_tokens):
            dropped += 1
            continue

        next_cursor = cursor + len(segment_tokens)
        if (
            not segment_tokens
            or next_cursor > len(script_tokens)
            or script_tokens[cursor:next_cursor] != segment_tokens
        ):
            return [], 0, False

        retained.append(scene)
        cursor = next_cursor

    if cursor != len(script_tokens):
        return [], 0, False

    return retained, dropped, True
