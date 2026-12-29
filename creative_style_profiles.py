#!/usr/bin/env python3
"""Original, Termux-safe creative style profiles for ShortAutoPro Studio.

These profiles are native ShortAutoPro implementations. They do not vendor
third-party Claude skill code, templates, characters, or reference assets.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

CREATIVE_STYLES = frozenset({"vox_explainer", "paper", "one_take"})
_ALIASES = {
    "vox": "vox_explainer",
    "vox explainer": "vox_explainer",
    "vox-explainer": "vox_explainer",
    "vox_explainer": "vox_explainer",
    "one take": "one_take",
    "one-take": "one_take",
    "onetake": "one_take",
    "one_take": "one_take",
}


def _key(value: Any) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    return re.sub(r"\s+", " ", value)


def normalize_creative_style(value: Any) -> str | None:
    """Return a canonical new style name, or None for an existing Studio style."""
    key = _key(value)
    return _ALIASES.get(key, key if key in CREATIVE_STYLES else None)


def style_settings(style: str) -> dict[str, Any]:
    """Small renderer contract shared by Remotion and native FFmpeg."""
    style = normalize_creative_style(style) or "standard"
    if style == "vox_explainer":
        return {"overlay": "vox", "transition": "cut", "transition_duration": 0.0,
                "eyebrow": "EXPLICAÇÃO", "camera": "editorial"}
    if style == "paper":
        return {"overlay": "paper", "transition": "wipeleft", "transition_duration": 0.22,
                "eyebrow": "CENA EM PAPEL", "camera": "diorama"}
    if style == "one_take":
        return {"overlay": "minimal", "transition": "fade", "transition_duration": 0.34,
                "eyebrow": "PLANO CONTÍNUO", "camera": "continuous"}
    return {"overlay": "none", "transition": "cut", "transition_duration": 0.0,
            "eyebrow": "", "camera": "standard"}


def _clean_overlay_text(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").replace("\x00", "").split()).strip()
    text = re.sub(r"[<>]", "", text)
    return text[:limit].rstrip()


def build_scene_overlay(style: str, segment: str, scene_number: int = 1) -> dict[str, str]:
    """Derive a compact on-screen heading only from the approved script segment."""
    settings = style_settings(style)
    if not normalize_creative_style(style):
        return {}
    source_text = _clean_overlay_text(segment)
    if not source_text:
        return {}
    sentence = re.split(r"(?<=[.!?])\s+", source_text, maxsplit=1)[0].strip()
    headline = sentence or source_text
    if len(headline) > 42:
        shortened = headline[:39].rsplit(" ", 1)[0].rstrip(" ,;:-")
        headline = (shortened or headline[:39].rstrip()) + "…"
    return {"eyebrow": f"{settings['eyebrow']} · {max(1, int(scene_number)):02d}",
            "headline": headline}


def continuous_camera_effect(start_progress: float, end_progress: float) -> dict[str, float | str]:
    """A deterministic, low-amplitude camera path shared across scene boundaries."""
    start = max(0.0, min(1.0, float(start_progress)))
    end = max(start, min(1.0, float(end_progress)))
    return {
        "zoom_start": round(1.015 + 0.045 * start, 6),
        "zoom_end": round(1.015 + 0.045 * end, 6),
        "pan": "continuous",
        "pan_start": round(0.12 + 0.62 * start, 6),
        "pan_end": round(0.12 + 0.62 * end, 6),
    }


__all__ = ["CREATIVE_STYLES", "normalize_creative_style", "style_settings",
           "build_scene_overlay", "continuous_camera_effect"]
