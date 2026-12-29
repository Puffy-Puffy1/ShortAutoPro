#!/usr/bin/env python3
"""Deterministic TTS engine selection policy; contains no runtime side effects."""
from __future__ import annotations


def select_tts_engine(
    requested: str,
    *,
    piper_executable_available: bool,
    piper_model_available: bool,
    edge_executable_available: bool,
) -> str:
    """Prefer a usable local Piper installation, otherwise fall back to Edge TTS.

    Explicit engine choices are returned unchanged; their normal validation
    remains in audio.py. Auto only selects Piper when both its executable and
    the configured model file are present.
    """
    engine = str(requested or "piper").strip().lower() or "piper"
    if engine != "auto":
        return engine
    if piper_executable_available and piper_model_available:
        return "piper"
    if edge_executable_available:
        return "edge"
    return "piper"
