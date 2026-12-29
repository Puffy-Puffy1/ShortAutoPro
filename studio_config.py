#!/usr/bin/env python3
"""Validated production profiles for the Termux-first ShortAutoPro Studio.

This module only configures the existing canonical pipeline. It does not create
or execute a second rendering path.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from typing import Any

from creative_style_profiles import CREATIVE_STYLES, normalize_creative_style

SHORT_DURATIONS = (30, 45, 60)
LONG_DURATIONS_MINUTES = (10, 15, 20)
VIDEO_STYLES = {
    "documentary",
    "cinematic",
    "storytelling",
    "animation",
    "anime",
    "cartoon",
    "minimal",
    "educational",
    "horror",
    "mystery",
    "historical",
    "nature",
    "technology",
}
VIDEO_STYLES.update(CREATIVE_STYLES)
STYLES = VIDEO_STYLES | {"auto"}


def _normalized_topic(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()


def resolve_studio_style(
    requested_style: str,
    *,
    theme: str = "",
    exact_topic: str = "",
) -> str:
    """Resolve auto to a repeatable editorial style based on the requested subject."""
    requested = str(requested_style or "auto").strip().lower()
    if requested != "auto":
        if requested not in VIDEO_STYLES:
            raise ValueError("estilo não suportado")
        return requested

    subject = _normalized_topic(" ".join((theme, exact_topic)))
    if not subject:
        return "storytelling"

    routes = (
        ("anime", ("anime", "manga")),
        ("cartoon", ("cartoon", "desenho animado")),
        ("animation", ("animation", "animacao", "animated", "animado")),
        ("horror", ("horror", "terror", "assombrado", "fantasma", "ghost", "haunted", "demon", "demonio", "monster", "monstro")),
        ("mystery", ("mystery", "misterio", "crime", "investigacao", "investigation", "desaparecimento", "conspiracao", "unexplained")),
        ("historical", ("history", "historia", "historic", "historical", "ancient", "antigo", "imperio", "guerra", "war", "biografia", "biography", "revolucao", "revolution", "civilizacao", "civilization")),
        ("nature", ("nature", "natureza", "animal", "animais", "wildlife", "fauna", "flora", "oceano", "ocean", "floresta", "forest", "climate", "clima", "ecology", "ecologia")),
        ("technology", ("technology", "tecnologia", "artificial intelligence", "inteligencia artificial", "software", "programacao", "programming", "robotica", "robotics", "computacao", "computing", "internet", "smartphone", "aplicativo", "inovacao", "innovation")),
        ("educational", ("science", "ciencia", "scientific", "cientifico", "matematica", "math", "physics", "fisica", "biology", "biologia", "quimica", "chemistry", "tutorial", "aula", "lesson", "education", "educacao", "how", "como", "why", "por que", "what is", "o que e", "explained", "explicado", "explain", "explicar")),
    )
    for style, terms in routes:
        if any(re.search(rf"\b{re.escape(term)}\b", subject) for term in terms):
            return style

    # Unknown subjects still avoid a documentary-only default. Hashing makes the
    # selected style stable for the same topic across retries and reproductions.
    digest = hashlib.sha256(subject.encode("utf-8")).digest()
    fallback_styles = ("storytelling", "cinematic", "educational")
    return fallback_styles[int.from_bytes(digest[:4], "big") % len(fallback_styles)]


def _clean_text(value: Any, *, limit: int = 120) -> str:
    text = " ".join(str(value or "").split()).strip()
    if len(text) > limit:
        raise ValueError(f"texto excede {limit} caracteres")
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("texto contém caracteres de controle")
    return text


def build_studio_config(
    video_format: str = "short",
    duration: int | None = None,
    *,
    theme: str = "",
    exact_topic: str = "",
    style: str = "auto",
    cloud_ai: bool = False,
) -> dict[str, Any]:
    """Return a bounded, reproducible production configuration.

    Duration is seconds for Shorts and minutes for long-form videos.
    """
    kind = str(video_format or "short").strip().lower()
    if kind not in {"short", "long"}:
        raise ValueError("formato deve ser 'short' ou 'long'")

    requested_style = str(style or "auto").strip().lower()
    requested_style = normalize_creative_style(requested_style) or requested_style
    if requested_style not in STYLES:
        raise ValueError("estilo não suportado")

    clean_theme = _clean_text(theme, limit=100)
    clean_exact_topic = _clean_text(exact_topic, limit=180)
    if clean_theme and clean_exact_topic:
        raise ValueError("escolha tema amplo ou assunto exato, não os dois")
    selected_style = resolve_studio_style(
        requested_style,
        theme=clean_theme,
        exact_topic=clean_exact_topic,
    )
    if kind == "long" and selected_style in CREATIVE_STYLES:
        raise ValueError("Vox Explainer, Paper e One Take são perfis curtos; vídeos longos usam os estilos tradicionais.")

    if kind == "short":
        seconds = 45 if duration is None else int(duration)
        if seconds not in SHORT_DURATIONS:
            raise ValueError("Shorts aceitam 30, 45 ou 60 segundos")
        scenes = {30: 16, 45: 24, 60: 32}[seconds]
        width, height, fps = 1080, 1920, 30
        min_words, max_words = 105, 125
        encoder_preset, crf = "veryfast", 20
        source_limit = 16000
        target_minutes = None
    else:
        minutes = 10 if duration is None else int(duration)
        if minutes not in LONG_DURATIONS_MINUTES:
            raise ValueError("vídeos longos aceitam 10, 15 ou 20 minutos")
        seconds = minutes * 60
        scenes = minutes * 3
        width, height, fps = 1280, 720, 24
        target_words = minutes * 140
        min_words = int(target_words * 0.92)
        max_words = int(target_words * 1.08)
        encoder_preset, crf = "ultrafast", 25
        source_limit = 60000
        target_minutes = minutes

    max_output_tokens = min(8192, max(1800, int(max_words * 1.75)))

    return {
        "format": kind,
        "duration_seconds": seconds,
        "duration_minutes": target_minutes,
        "orientation": "portrait" if height > width else "landscape",
        "width": width,
        "height": height,
        "fps": fps,
        "scene_count": scenes,
        "script_min_words": min_words,
        "script_max_words": max_words,
        "script_max_output_tokens": max_output_tokens,
        "source_max_chars": source_limit,
        "theme": clean_theme,
        "exact_topic": clean_exact_topic,
        "style": selected_style,
        "free_mode": not bool(cloud_ai),
        "render_preset": encoder_preset,
        "render_crf": crf,
    }



def script_length_valid(word_count: int, min_words: int, max_words: int) -> bool:
    """Validate script length against the active profile's inclusive range."""
    try:
        count = int(word_count)
        minimum = max(0, int(min_words))
        maximum = max(minimum, int(max_words))
    except (TypeError, ValueError):
        return False
    return minimum <= count <= maximum

def apply_studio_config(config: dict[str, Any]) -> None:
    """Apply a validated profile after config.sh has been loaded."""
    required = {
        "format", "duration_seconds", "width", "height", "fps",
        "scene_count", "script_min_words", "script_max_words",
        "script_max_output_tokens", "source_max_chars", "style",
        "render_preset", "render_crf",
    }
    missing = required.difference(config)
    if missing:
        raise ValueError("configuração incompleta: " + ",".join(sorted(missing)))

    values = {
        "SAP_STUDIO_FORMAT": str(config["format"]),
        "SAP_STUDIO_DURATION_SECONDS": str(int(config["duration_seconds"])),
        "SAP_STUDIO_WIDTH": str(int(config["width"])),
        "SAP_STUDIO_HEIGHT": str(int(config["height"])),
        "SAP_STUDIO_FPS": str(int(config["fps"])),
        "SAP_STUDIO_SCENE_COUNT": str(int(config["scene_count"])),
        "SAP_STUDIO_SCRIPT_MIN_WORDS": str(int(config["script_min_words"])),
        "SAP_STUDIO_SCRIPT_MAX_WORDS": str(int(config["script_max_words"])),
        "SAP_STUDIO_SCRIPT_MAX_OUTPUT_TOKENS": str(int(config["script_max_output_tokens"])),
        "SAP_STUDIO_SOURCE_MAX_CHARS": str(int(config["source_max_chars"])),
        "SAP_STUDIO_STYLE": str(config["style"]),
        "SAP_RENDER_V2_PRESET": str(config["render_preset"]),
        "SAP_RENDER_V2_CRF": str(int(config["render_crf"])),
        "SAP_STUDIO_FONT": os.getenv("SAP_STUDIO_FONT", "Montserrat").strip() or "Montserrat",
        "SAP_COLOR_LUT": os.getenv("SAP_COLOR_LUT", "cinematic_soft").strip() or "cinematic_soft",
        "SAP_MAP_OVERLAYS": os.getenv("SAP_MAP_OVERLAYS", "auto").strip() or "auto",
        "SHORT_TARGET_DURATION_SECONDS": str(int(config["duration_seconds"])),
        "SHORT_QTD_CENAS": str(int(config["scene_count"])),
        "SAP_MIN_FREE_GB": "2.5" if config["format"] == "long" else "1.2",
        "SAP_STAGE_TIMEOUT_DEFAULT_SECONDS": "1800" if config["format"] == "long" else "600",
    }
    for key, value in values.items():
        os.environ[key] = value

    free_mode = bool(config.get("free_mode", True))
    os.environ["SAP_FREE_MODE"] = "1" if free_mode else "0"
    if free_mode:
        os.environ.pop("GEMINI_API_KEY", None)

    theme = _clean_text(config.get("theme", ""), limit=100)
    exact_topic = _clean_text(config.get("exact_topic", ""), limit=180)
    if theme:
        os.environ["SHORT_TEMA"] = theme
    if exact_topic:
        os.environ["SHORT_TOPIC_EXACT"] = exact_topic
    else:
        os.environ.pop("SHORT_TOPIC_EXACT", None)


__all__ = [
    "SHORT_DURATIONS",
    "LONG_DURATIONS_MINUTES",
    "STYLES",
    "resolve_studio_style",
    "build_studio_config",
    "script_length_valid",
    "apply_studio_config",
]
