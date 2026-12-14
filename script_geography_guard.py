#!/usr/bin/env python3
"""Narrow, topic-scoped corrections for known geographic translation artifacts."""
from __future__ import annotations

import re
from typing import Any


_DYATLOV_TOPIC = re.compile(r"\\b(?:dyatlov|passo\\s+dyatlov)\\b", re.IGNORECASE)
_EASTERN_SLOPE_COAST = re.compile(
    r"\\bcosta(?P<rest>\\s+(?:leste|oeste|norte|sul)\\s+da\\s+montanha\\s+kholat\\s+syakhl)\\b",
    re.IGNORECASE,
)


def normalize_dyatlov_geographic_terms(
    script: str,
    topic: str,
) -> tuple[str, list[dict[str, Any]]]:
    """Replace 'costa ... da montanha Kholat Syakhl' with 'encosta ...'.

    The rule is scoped to the Dyatlov topic and the complete named-mountain
    phrase, so it cannot rewrite ordinary coastal geography or other topics.
    No facts, dates, or narration segments are added or removed.
    """
    text = str(script or "")
    if not _DYATLOV_TOPIC.search(str(topic or "")):
        return text, []

    corrected, count = _EASTERN_SLOPE_COAST.subn(r"encosta\\g<rest>", text)
    if not count:
        return text, []

    return corrected, [{
        "rule": "DYATLOV_MOUNTAIN_SLOPE_NOT_COAST",
        "replacements": count,
        "from": "costa",
        "to": "encosta",
        "scope": "Kholat Syakhl named mountain phrase only",
    }]


__all__ = ["normalize_dyatlov_geographic_terms"]
