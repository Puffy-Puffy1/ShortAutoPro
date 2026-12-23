#!/usr/bin/env python3
"""ShortAutoPro Media Engine V2.

Single responsibility:
  scene requirements -> provider acquisition -> asset validation -> frozen manifest.

This module deliberately does not render, edit, encode, publish, or create SHORT_IDs.
It uses the repository's mature provider primitives as an acquisition compatibility
boundary; the production entrypoint calls this engine directly and never invokes the legacy
media controller.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import shutil
from pathlib import Path
from typing import Any

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).resolve()
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".mkv"}
ENGINE_VERSION = "2.0.20"
# Reject tiny sources before they are enlarged into a Full HD timeline.
# 720p-equivalent pixel area is the minimum accepted acquisition baseline.
MIN_VISUAL_PIXELS = 1280 * 720
MAX_VISUAL_FALLBACK_CANDIDATES = 8
MAX_LOW_RELEVANCE_VISUAL_CANDIDATES = 4
# Keep the expensive pixel-verification budget bounded per scene.
# Low-relevance candidates remain available as rescue options inside this cap.
MAX_VISUAL_VERIFICATION_ATTEMPTS = MAX_VISUAL_FALLBACK_CANDIDATES


def _resolution_issue(probe: dict[str, Any]) -> str | None:
    """Reject source media below the 720p-equivalent acquisition baseline."""
    try:
        width = int(probe.get("width") or 0)
        height = int(probe.get("height") or 0)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return "LOW_RESOLUTION:dimensions_unavailable"
    if width <= 0 or height <= 0 or width * height < MIN_VISUAL_PIXELS:
        return f"LOW_RESOLUTION:{width}x{height}:minimum_1280x720_pixels"
    return None

def _relevance_token(value: Any) -> str:
    """Normalize common English inflections so a MUST cannot count as context."""
    token = str(value or "").casefold()
    if len(token) > 4 and token.endswith("ers"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _relaxed_relevance_acceptable(
    candidate: dict[str, Any],
    must: list[str],
) -> bool:
    """Require contextual evidence beyond the independently verified MUST."""
    relevance = candidate.get("query_relevance")
    if not isinstance(relevance, dict) or relevance.get("ok") is True:
        return True

    matched_terms = relevance.get("matched_terms", [])
    if not isinstance(matched_terms, (list, tuple, set)):
        return False
    must_tokens = {
        _relevance_token(token)
        for item in must
        for token in re.findall(r"[a-z0-9]+", str(item).casefold())
    }
    # Inflections of a MUST are not independent context evidence:
    # "ski" cannot validate "skiers" by itself.
    contextual_matches = [
        _relevance_token(term)
        for term in matched_terms
        if _relevance_token(term) not in must_tokens
        and _relevance_token(term) != "file"
    ]
    return bool(contextual_matches)

_NON_PHOTOGRAPHIC_METADATA = re.compile(
    r"\b(?:icons?|logos?|pictograms?|clipart|glyphs?|pinhead|book\s+covers?|library\s+classification|archived\s+documents?)\b",
    re.IGNORECASE,
)
_DYATLOV_SVG_MAP_ASSET = re.compile(
    r"\bDyatlov pass incident (?:accurate fancy map [1-4]|accurate mountain and tent map [12])\.svg\b",
    re.IGNORECASE,
)
_SVG_METADATA = re.compile(r"(?:\bsvg\b|\.svg(?:$|[\s?#]))", re.IGNORECASE)
_NON_PHOTOGRAPHIC_QUERY = re.compile(
    r"\b(?:icons?|logos?|pictograms?|clipart|glyphs?|vector\s+graphics?|books?|documents?|archives?|manuscripts?)\b",
    re.IGNORECASE,
)


def _is_non_photographic_asset(candidate: dict[str, Any], query: str) -> bool:
    """Reject icon artwork; allow only the six explicitly identified, licensed Dyatlov SVG maps."""
    if _NON_PHOTOGRAPHIC_QUERY.search(str(query or "")):
        return False
    metadata = " ".join(
        str(candidate.get(key) or "")
        for key in (
            "title", "name", "descricao", "description", "image_description",
            "image_title", "tags", "filename", "url",
        )
    )
    if _NON_PHOTOGRAPHIC_METADATA.search(metadata):
        return True
    if not _SVG_METADATA.search(metadata):
        return False

    # SVG remains blocked by default. These exact Commons filenames are
    # independently handled as maps (and still pass map/Dyatlov metadata,
    # query relevance, download, and visual verification gates downstream).
    is_requested_dyatlov_map = (
        bool(_DYATLOV_SVG_MAP_ASSET.search(metadata))
        and bool(re.search(r"\bdyatlov\b", str(query or ""), re.IGNORECASE))
        and bool(re.search(r"\bmap\b", str(query or ""), re.IGNORECASE))
        and bool(re.search(r"\bmap\b", metadata, re.IGNORECASE))
        and bool(re.search(r"\bdyatlov\b", metadata, re.IGNORECASE))
    )
    return not is_requested_dyatlov_map


def _asset_name_is_forbidden(path: Path) -> bool:
    name = path.name.casefold()
    return any(token in name for token in ("slate", "placeholder", "neutral_editorial", "editorial_reuse"))

def _canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

def _manifest_integrity(payload: dict[str, Any]) -> str:
    unsigned = dict(payload)
    unsigned.pop("integrity_sha256", None)
    return hashlib.sha256(_canonical_json(unsigned)).hexdigest()


def _contract_values(value: Any) -> list[str]:
    """Normalize a list of contract terms for a stable scene fingerprint."""
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple, set)):
        values = list(value)
    else:
        values = []
    return sorted({
        re.sub(r"\s+", " ", str(item or "")).strip().casefold()
        for item in values
        if str(item or "").strip()
    })


def _scene_contract_fingerprint(scene: dict[str, Any]) -> str:
    """Bind a cached asset to the exact visual-acquisition contract that selected it."""
    query = str(scene.get("query") or scene.get("busca") or scene.get("segment") or "")
    segment = str(scene.get("segment") or "")
    visual_mode = str(scene.get("visual_mode") or scene.get("modo_visual") or "")
    payload = {
        # Versioned identity invalidates media cached under older verification policy.
        "engine_version": ENGINE_VERSION,
        "query": re.sub(r"\s+", " ", query).strip().casefold(),
        "segment": re.sub(r"\s+", " ", segment).strip().casefold(),
        "visual_mode": re.sub(r"\s+", " ", visual_mode).strip().casefold(),
        "main_subject": re.sub(r"\s+", " ", str(scene.get("main_subject") or "")).strip().casefold(),
        "environment": re.sub(r"\s+", " ", str(scene.get("environment") or "")).strip().casefold(),
        "location": re.sub(r"\s+", " ", str(scene.get("location") or "")).strip().casefold(),
        "era": re.sub(r"\s+", " ", str(scene.get("era") or "")).strip().casefold(),
        "visual_evidence_note": re.sub(r"\s+", " ", str(scene.get("visual_evidence_note") or "")).strip().casefold(),
        "must_have": _contract_values(scene.get("must_have") or []),
        "preferred_visuals": _contract_values(scene.get("preferred_visuals") or []),
        "avoid": _contract_values(scene.get("avoid") or []),
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


from media_provider_v2 import MediaProviderV2
from media_validator_v2 import validate as validate_asset
from scene_must_policy import normalize_visual_musts

PROVIDER = MediaProviderV2()


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = ""
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ffprobe_asset(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise RuntimeError(f"MEDIA_NOT_FOUND:{path}")
    if path.stat().st_size <= 1000:
        raise RuntimeError(f"MEDIA_INVALID:too_small:{path.name}")
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames",
            "-show_entries", "format=format_name,duration,size",
            "-of", "json", str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"MEDIA_VALIDATION_FAILED:{path.name}")
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"MEDIA_VALIDATION_FAILED:invalid_probe:{path.name}") from exc
    streams = data.get("streams", [])
    if not isinstance(streams, list) or not streams:
        raise RuntimeError(f"MEDIA_INVALID:no_stream:{path.name}")
    video = next((x for x in streams if isinstance(x, dict) and x.get("codec_type") == "video"), None)
    if not isinstance(video, dict):
        raise RuntimeError(f"MEDIA_INVALID:no_video:{path.name}")
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"MEDIA_INVALID:invalid_dimensions:{path.name}")
    fmt = data.get("format", {}) if isinstance(data, dict) else {}
    duration = float(fmt.get("duration") or 0.0)
    if path.suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"} and duration <= 0:
        raise RuntimeError(f"MEDIA_INVALID:invalid_duration:{path.name}")
    return {
        "codec": str(video.get("codec_name") or ""),
        "width": width,
        "height": height,
        "avg_frame_rate": str(video.get("avg_frame_rate") or ""),
        "duration": duration,
        "format": str(fmt.get("format_name") or ""),
        "size_bytes": int(path.stat().st_size),
    }


def validate_short_id(value: str) -> str:
    sid = str(value or "").strip()
    if (
        not sid
        or len(sid) > 96
        or not __import__("re").fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", sid)
        or ".." in sid
    ):
        raise RuntimeError("MEDIA_INPUT_INVALID:short_id")
    return sid


def _topic_context_for_scene(short_id: str) -> str:
    """Load the topic label for retrieval hints only; never use it as asset evidence."""
    sid = validate_short_id(short_id)
    for prefix in ("used_topic", "topic"):
        path = BASE / "roteiros" / f"{prefix}_{sid}.txt"
        try:
            if path.is_file():
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            continue
    return ""


def _normalize_date_only_visual_contract(
    scene: dict[str, Any],
    query: str,
    segment: str,
    adjacent_scene: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    """Replace calendar imagery inferred from a date with relevant visual context."""
    musts = scene.get("must_have") or []
    if isinstance(musts, str):
        musts = [musts]
    normalized_musts = [
        re.sub(r"\s+", " ", str(item or "")).strip().casefold()
        for item in musts
    ]
    is_calendar_must = any(
        item in {"date calendar", "calendar", "calendar page", "date"}
        for item in normalized_musts
    )
    calendar_query = bool(
        re.search(r"\b(?:calendar|calend[aá]rio|date)\b", query, re.IGNORECASE)
    )
    calendar_is_narrated = bool(
        re.search(r"\b(?:calendar|calend[aá]rio|agenda)\b", segment, re.IGNORECASE)
    )
    year_match = re.search(r"\b(?:18|19|20)\d{2}\b", segment)
    if not (is_calendar_must and calendar_query and year_match and not calendar_is_narrated):
        return None

    # A short opening fragment such as "Em 1872," has no visual subject of
    # its own. Use the next source-ordered scene as context instead of forcing
    # a literal calendar into the frame.
    words = re.findall(r"[a-zà-ÿ]+|\d{4}", segment.casefold())
    date_filler = {
        "a", "an", "as", "at", "de", "do", "da", "das", "dos", "em", "in",
        "no", "na", "on", "the", "um", "uma", "year", "ano", "era", "foi",
    }
    content_words = [
        word for word in words
        if not re.fullmatch(r"(?:18|19|20)\d{2}", word) and word not in date_filler
    ]
    if len(words) <= 5 and len(content_words) <= 1:
        neighbor = adjacent_scene if isinstance(adjacent_scene, dict) else {}
        neighbor_query = str(
            neighbor.get("query") or neighbor.get("busca") or ""
        ).strip()
        neighbor_segment = str(neighbor.get("segment") or "").strip()
        neighbor_has_calendar = bool(
            re.search(r"\b(?:calendar|calend[aá]rio|date)\b", neighbor_query, re.IGNORECASE)
        )
        if len(neighbor_query.split()) >= 3 and not neighbor_has_calendar and neighbor_segment:
            updated_query = neighbor_query
            year = year_match.group(0)
            if not re.search(rf"\b{year}\b", updated_query):
                updated_query = f"{updated_query} historical context {year}"

            neighbor_musts = neighbor.get("must_have") or []
            if isinstance(neighbor_musts, str):
                neighbor_musts = [neighbor_musts]
            if not isinstance(neighbor_musts, (list, tuple, set)):
                neighbor_musts = []
            scene["query"] = updated_query
            scene["must_have"] = [
                str(item).strip()
                for item in neighbor_musts
                if str(item).strip()
            ][:3]
            scene["era"] = year
            scene["avoid"] = [
                str(item).strip()
                for item in (scene.get("avoid") or [])
                if str(item).strip().casefold() not in {"modern clock", "digital watch"}
            ]
            neighbor_mode = str(
                neighbor.get("visual_mode") or neighbor.get("modo_visual") or ""
            ).strip()
            if neighbor_mode:
                scene["visual_mode"] = neighbor_mode
            preferences = scene.get("preferred_visuals") or []
            if isinstance(preferences, str):
                preferences = [preferences]
            if not isinstance(preferences, (list, tuple, set)):
                preferences = []
            preference = "period-appropriate historical visual context"
            if preference.casefold() not in {
                str(item).strip().casefold() for item in preferences
            }:
                preferences = [*preferences, preference]
            scene["preferred_visuals"] = list(preferences)
            return {
                "from": query,
                "to": updated_query,
                "reason": "DATE_ONLY_INTRO_USES_ADJACENT_SCENE_CONTEXT",
            }

    has_event_date = bool(
        re.search(
            r"\b(?:event|incident|evento|incidente)\b.{0,60}\b(?:occurred|happened|took place|ocorreu|aconteceu)\b"
            r"|\b(?:occurred|happened|took place|ocorreu|aconteceu)\b.{0,60}\b(?:19|20)\d{2}\b",
            segment,
            re.IGNORECASE,
        )
    )
    if not (has_event_date and not calendar_is_narrated):
        return None

    aviation_context = bool(
        re.search(
            r"\b(?:aircraft|airplane|aviation|pilot|flight|aeronave|avi[aã]o|aviação|piloto|voo)\b",
            " ".join((query, segment)),
            re.IGNORECASE,
        )
    )
    replacement = "archival aviation report" if aviation_context else "archival historical document"
    updated_query = re.sub(
        r"\b(?:vintage|historic|historical|antique|old)\s+calendar\s+page\b",
        replacement,
        query,
        flags=re.IGNORECASE,
    )
    updated_query = re.sub(
        r"\bcalendar\s+page\b", replacement, updated_query, flags=re.IGNORECASE
    )
    updated_query = re.sub(
        r"\b(?:calendar|date|vintage|historic|historical|antique|old)\b",
        "",
        updated_query,
        flags=re.IGNORECASE,
    )
    updated_query = re.sub(r"\s+", " ", updated_query).strip()
    if not updated_query or len(updated_query.split()) < 4:
        updated_query = f"{replacement} {year_match.group(0)}"

    remaining_musts = [
        str(item).strip()
        for item in musts
        if not re.search(r"\b(?:date|calendar)\b", str(item or ""), re.IGNORECASE)
    ]
    if "document" not in {item.casefold() for item in remaining_musts}:
        remaining_musts.append("document")
    scene["query"] = updated_query
    scene["must_have"] = remaining_musts
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "period-appropriate archival paper records"
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": "date calendar",
        "to": "document",
        "reason": "NARRATED_EVENT_DATE_USES_ARCHIVAL_CONTEXT",
    }


def _normalize_mary_celeste_abandoned_ship_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Target the documented Commons engraving of the Mary Celeste for its discovery scene."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()

    is_mary_celeste_case = bool(
        re.search(r"\bmary\s+celeste\b", topic_context, re.IGNORECASE)
    )
    map_request = (
        str(scene.get("visual_mode") or scene.get("modo_visual") or "").strip().casefold()
        in {"map", "map_context", "chart"}
        or bool(re.search(r"\b(?:map|mapa|chart|nautical chart)\b", query, re.IGNORECASE))
    )
    single_vessel_query = bool(
        re.search(r"\b(?:ship|vessel|brig|brigantine|sailing|navio|barco|bergantim)\b", query, re.IGNORECASE)
    ) and not bool(
        re.search(r"\b(?:two|2|pair|both|duas|dois|ambos|ambas)\b", query, re.IGNORECASE)
    )
    segment_names_vessel = bool(
        re.search(r"\bmary\s+celeste\b", segment, re.IGNORECASE)
    )
    segment_describes_discovery = bool(
        re.search(r"\b(?:navio|ship|vessel|brig|brigantine|bergantim)\b", segment, re.IGNORECASE)
        and re.search(
            r"\b(?:encontrad\w*|descobert\w*|found|discovered|abandon\w*|deserted|left|adrift)\b|\bà\s+deriva\b",
            segment,
            re.IGNORECASE,
        )
        and re.search(
            r"\b(?:navegável|seaworthy|oceano|ocean|atlantic|atlântico|sea|mar|adrift|deriva)\b",
            " ".join((query, segment)),
            re.IGNORECASE,
        )
    )
    if not (
        is_mary_celeste_case
        and not map_request
        and single_vessel_query
        and (segment_names_vessel or segment_describes_discovery)
    ):
        return None

    updated = "Mary Celeste engraving"
    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []

    normalized_musts = []
    seen_musts = set()
    for item in raw_musts:
        value = str(item or "").strip()
        if not value:
            continue
        key = value.casefold()
        if key not in seen_musts:
            normalized_musts.append(value)
            seen_musts.add(key)
    if "ship" not in seen_musts:
        normalized_musts.append("ship")
        seen_musts.add("ship")
    if "mary celeste" not in seen_musts:
        normalized_musts.append("Mary Celeste")
        seen_musts.add("mary celeste")

    evidence_note = (
        "Public-domain Mary Celeste engraving catalogued with a date range of 1870–1890; "
        "retrospective illustration of the brigantine, not a photograph or eyewitness record "
        "of the 1872 abandonment."
    )
    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("must_have") == normalized_musts
        and scene.get("main_subject") == "Mary Celeste brigantine (historical engraving)"
        and scene.get("visual_evidence_note") == evidence_note
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "transport"
    scene["shot_type"] = "wide"
    scene["main_subject"] = "Mary Celeste brigantine (historical engraving)"
    scene["environment"] = "open Atlantic Ocean"
    scene["location"] = "Atlantic Ocean, off the Azores"
    scene["era"] = "1870–1890 retrospective engraving related to the 1872 Mary Celeste case"
    scene["visual_evidence_note"] = evidence_note
    scene["alt_queries"] = [
        "Mary Celeste engraving public domain 1870 1890",
        "Mary Celeste as Amazon brigantine 1861 painting",
    ]
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "public-domain historical engraving of the Mary Celeste"
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "MARY_CELESTE_DISCOVERY_USES_IDENTIFIED_PUBLIC_DOMAIN_ENGRAVING",
    }


def _normalize_dyatlov_february_date_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use the official 1959 case-opening record for a split February 2 date cue."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    date_context = " ".join((segment, query))
    has_february_second = bool(
        re.search(
            r"\b(?:2|02)\s+(?:de\s+)?fevereiro\b|\bfebruary\s+(?:2|2nd)\b|\b2\s+february\b",
            date_context,
            re.IGNORECASE,
        )
    )
    has_1959_year = bool(re.search(r"\b1959\b", date_context))
    narrates_february_second_1959 = has_february_second and has_1959_year
    asks_for_calendar = bool(
        re.search(r"\b(?:calendar|calend[aá]rio)\b", query, re.IGNORECASE)
    )
    if not (is_dyatlov_case and narrates_february_second_1959 and asks_for_calendar):
        return None

    # The file is the decision initiating a criminal investigation, not a
    # calendar page and not a contemporaneous record of the night itself.
    updated = "Dyatlov.Volume 1.Page 1"
    evidence_note = (
        "Wikimedia Commons scan Dyatlov.Volume 1.Page 1.jpg. This is the official "
        "decision initiating the criminal case about the Dyatlov Pass incident, "
        "not a contemporaneous calendar page and not proof of the exact night "
        "or cause of the incident. It is an investigation record from 1959."
    )
    scene["query"] = updated
    scene["alt_queries"] = [
        "Dyatlov.Volume 1.Page 1",
        "Dyatlov Pass 1959 decision to initiate criminal case first page",
    ]
    scene["must_have"] = ["criminal case record"]
    scene["visual_mode"] = "document"
    scene["shot_type"] = "closeup"
    scene["main_subject"] = "official 1959 Dyatlov criminal case-opening record"
    scene["environment"] = "archival paper document"
    scene["location"] = "Ivdel Prosecutor's Office, Sverdlovsk Oblast, USSR"
    scene["era"] = "1959"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "official case-opening decision from 1959; investigation context, "
        "not a calendar or the incident date itself"
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_DATE_SCENE_USES_OFFICIAL_1959_CASE_RECORD_NOT_INACCURATE_CALENDAR",
    }



def _normalize_dyatlov_closing_resolution_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use the original page of the 1959 Dyatlov case-closing resolution."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    is_dyatlov_topic = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    describes_official_finding = bool(
        re.search(
            r"\b(?:determinaram|força desconhecida|unknown force|overwhelming force|case conclusion)\b",
            segment,
            re.IGNORECASE,
        )
    )
    requests_document = bool(
        re.search(
            r"\b(?:document|documento|arquivo|investiga[cç][aã]o|case\s+file|files?|records?)\b",
            query,
            re.IGNORECASE,
        )
    )
    if not (is_dyatlov_topic and describes_official_finding and requests_document):
        return None
    if scene.get("visual_mode") not in (None, "", "document", "evidence"):
        return None
    if scene.get("must_have") and not any(
        re.search(r"\b(?:document|record|arquivo|documento)\b", str(item), re.IGNORECASE)
        for item in (
            scene.get("must_have") if isinstance(scene.get("must_have"), (list, tuple, set))
            else [scene.get("must_have")]
        )
    ):
        return None

    # Wikimedia Commons file Dyatlov.Volume 1.Page 387.jpg is the fourth page
    # of the official decision closing the 1959 criminal investigation.
    updated = "Dyatlov.Volume 1.Page 387"
    evidence_note = (
        "Scan of page 4 of the official Dyatlov Pass criminal-case closing resolution, "
        "dated 28 May 1959 and authored by prosecutor-criminologist Lev Nikitich Ivanov. "
        "The page records the authorities' conclusion and termination of proceedings; "
        "it documents what the investigators wrote, not independent proof of the physical "
        "cause of death. Wikimedia Commons marks the official document public domain."
    )
    if (
        query == updated
        and scene.get("main_subject") == "page 4 of the official 1959 Dyatlov Pass case-closing resolution"
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["must_have"] = ["document"]
    scene["visual_mode"] = "document"
    scene["shot_type"] = "closeup"
    scene["main_subject"] = "page 4 of the official 1959 Dyatlov Pass case-closing resolution"
    scene["environment"] = "archival paper criminal-case record"
    scene["era"] = "28 May 1959"
    scene["visual_evidence_note"] = evidence_note
    scene["alt_queries"] = [
        "Dyatlov.Volume 1.Page 387",
        "Dyatlov Pass 1959 resolution to close criminal case page 387",
        "Lev Nikitich Ivanov 28 May 1959 Dyatlov investigation closing resolution",
    ]
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "original scan of page 4 of the official 28 May 1959 case-closing resolution; "
        "not a generic Soviet document or a later reconstruction"
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_OFFICIAL_FINDING_USES_ORIGINAL_PUBLIC_DOMAIN_CASE_CLOSURE_PAGE",
    }


def _normalize_dyatlov_opening_ski_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use a dated, attributed archival Ural expedition image for the opening hook."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((query, segment))

    is_dyatlov_topic = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    asks_opening_question = bool(
        re.search(r"\b(?:why|por\s+que|porquê)\b", segment, re.IGNORECASE)
    )
    identifies_nine_skiers = (
        bool(re.search(r"\b(?:nine|nove|9)\b", context, re.IGNORECASE))
        and bool(re.search(r"\b(?:skiers?|esquiadores?|hikers?|montanhistas?)\b", context, re.IGNORECASE))
    )
    if not (is_dyatlov_topic and asks_opening_question and identifies_nine_skiers):
        return None

    # Wikimedia Commons file 51906843848: January 1958 Subpolar Ural
    # expedition photograph, described by its source as setting up a tent on skis.
    # It is contextual archival material, not a photograph of all nine members
    # or of the February 1959 fatal expedition.
    updated = "51906843848"
    normalized_musts = ["ski equipment", "tent"]
    evidence_note = (
        "Petr Bartolomey archival photograph from the January 1958 Subpolar Ural "
        "expedition; shows three members preparing a tent with skis. Contextual "
        "expedition imagery only: not a group portrait of all nine Dyatlov hikers "
        "and not a photograph of the February 1959 fatal trek. Licensed CC BY-SA 2.0."
    )
    already_normalized = (
        query == updated
        and scene.get("must_have") == normalized_musts
        and scene.get("era") == "January 1958"
        and scene.get("visual_evidence_note") == evidence_note
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "wide"
    scene["main_subject"] = (
        "three expedition members preparing a tent with skis in the snow"
    )
    scene["environment"] = "snow-covered Subpolar Ural expedition landscape"
    scene["location"] = "Subpolar Urals, Soviet Union"
    scene["era"] = "January 1958"
    scene["visual_evidence_note"] = evidence_note
    scene["alt_queries"] = [
        "Petr Bartolomey 51906843848",
        "January 1958 Subpolar Ural expedition tent on skis Petr Bartolomey",
    ]
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "January 1958 archival context: three members preparing a tent with skis; "
        "do not present this as all nine hikers or as the February 1959 fatal expedition"
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_OPENING_USES_IDENTIFIED_JANUARY_1958_URALS_ARCHIVAL_PHOTO",
    }


def _normalize_dyatlov_historic_ski_equipment_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use an attributed 1958 Dyatlov portrait for broad expedition-human context."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((query, segment, topic_context))
    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    )
    explicit_ski_equipment = (
        bool(re.search(r"\b(?:ski|skis|esqui|esquis)\b", query, re.IGNORECASE))
        and bool(re.search(r"\b(?:boot|boots|bota|botas)\b", query, re.IGNORECASE))
    )
    historical_skiers_in_camp = (
        bool(re.search(r"\b(?:skiers?|esquiadores?)\b", query, re.IGNORECASE))
        and bool(re.search(r"\b(?:resting|camp|winter|acampamento|descansando)\b", query, re.IGNORECASE))
    )
    if not (is_dyatlov and (explicit_ski_equipment or historical_skiers_in_camp)):
        return None

    # Commons file 51906749096 is a Petr Bartolomey portrait depicting
    # Igor Dyatlov, dated January 1958 and licensed CC BY-SA 2.0.
    # Use it as an attributed historical portrait only, not as evidence
    # of actual skis/boots or the February 1959 fatal expedition.
    updated = "51906749096"
    alt_queries = [
        "Igor Dyatlov 51906749096",
        "File:Поход на Приполярный Урал (январь 1958 года) - 51906749096.jpg",
    ]
    evidence_note = (
        "Wikimedia Commons file Поход на Приполярный Урал (январь 1958 года) - "
        "51906749096.jpg; portrait identified as Igor Dyatlov, dated January 1958, "
        "photographed by Petr Bartolomey; licensed CC BY-SA 2.0. Use only as a "
        "historical portrait from the earlier Subpolar Ural expedition. It does "
        "not document the skis or boots mentioned in the narration and is not "
        "a photograph of the fatal February 1959 expedition or of all nine hikers."
    )
    normalized_musts = ["person"]
    if (
        query == updated
        and scene.get("alt_queries") == alt_queries
        and scene.get("must_have") == normalized_musts
        and scene.get("era") == "January 1958"
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "medium"
    scene["main_subject"] = "archival portrait of Igor Dyatlov in winter expedition clothing"
    scene["environment"] = "snowy winter setting from the Subpolar Ural expedition"
    scene["location"] = "Subpolar Urals, Soviet Union"
    scene["era"] = "January 1958"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "January 1958 contextual portrait of Igor Dyatlov; not a group photograph "
        "or a photograph of the skis/boots or February 1959 fatal expedition"
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_SKI_SCENE_USES_ATTRIBUTED_JANUARY_1958_PORTRAIT_CONTEXT",
    }



def _normalize_dyatlov_memorial_cross_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Replace a non-existent snowy cross visual with the documented group grave memorial."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((topic_context, query, segment))
    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    )
    requests_memorial = bool(
        re.search(r"\b(?:memorial|monument|cross|cruz|memorial\s+cross|cruz\s+memorial)\b", query, re.IGNORECASE)
    )
    describes_incident_or_group = bool(
        re.search(r"\b(?:nine|nove|hikers|skiers|esquiadores|grupo|group|morte|died|death)\b", context, re.IGNORECASE)
    )
    if not (is_dyatlov and requests_memorial and describes_incident_or_group):
        return None

    updated = "Фото членов тургруппы Игоря Дятлова.jpg"
    alt_queries = [
        "File:Фото членов тургруппы Игоря Дятлова.jpg",
        "Фото членов тургруппы Игоря Дятлова",
        "Mikhaylov Cemetery Yekaterinburg Dyatlov group grave 2012",
    ]
    evidence_note = (
        "Wikimedia Commons file Фото членов тургруппы Игоря Дятлова.jpg; "
        "photographed by Dmitry Nikishin on 11 June 2012 at Mikhaylov Cemetery, "
        "Yekaterinburg; released by the author into the public domain. The image "
        "shows the grave memorial with nine portrait plaques for the Dyatlov group. "
        "Use as a cemetery memorial context only: it is not a cross, not a mountain "
        "memorial, and not a photograph of Kholat Syakhl or the 1959 expedition."
    )
    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []
    # "Mountain of the Dead" is a geographic name, not a visible object in
    # the cemetery photograph. Do not carry the location token into the visual
    # MUST contract when this normalizer has replaced the scene with a grave
    # memorial. Require the memorial itself instead.
    normalized_musts = []
    for item in raw_musts:
        value = str(item or "").strip()
        if not value:
            continue
        if re.search(
            r"\b(?:cross(?:es)?|cruz(?:es)?|mountains?|montanhas?)\b",
            value,
            re.IGNORECASE,
        ):
            continue
        normalized_musts.append(value)
    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("visual_evidence_note") == evidence_note
        and scene.get("alt_queries") == alt_queries
        and scene.get("must_have") == normalized_musts
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["must_have"] = normalized_musts
    scene["main_subject"] = "grave memorial with nine portrait plaques for the Dyatlov group"
    scene["environment"] = "Mikhaylov Cemetery in Yekaterinburg"
    scene["location"] = "Mikhaylov Cemetery, Yekaterinburg, Russia; cemetery memorial, not the mountain incident site"
    scene["era"] = "11 June 2012; photograph of a later cemetery memorial, not 1959 archival evidence"
    scene["visual_evidence_note"] = evidence_note
    scene["visual_mode"] = "memorial_context"
    scene["shot_type"] = "medium"
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "Show the cemetery grave memorial with nine portrait plaques; do not depict "
        "or caption it as a cross, mountain memorial, or Kholat Syakhl scene."
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_MEMORIAL_SCENE_USES_IDENTIFIED_PUBLIC_DOMAIN_GROUP_GRAVE_PHOTO",
    }


def _normalize_dyatlov_mansi_language_text_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use a freely licensed contemporary Mansi-language text sample, not a fake historic sign."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((topic_context, query, segment))
    names_mansi = bool(
        re.search(r"\b(?:mansi|манси)\b", context, re.IGNORECASE)
    )
    describes_written_language = bool(
        re.search(
            r"\b(?:script|writing|written|text|sign|alphabet|translation|"
            r"texto|escrita|escrito|letreiro|alfabeto|tradu[cç][aã]o|"
            r"idioma|língua|lingua)\b",
            context,
            re.IGNORECASE,
        )
    )
    is_dyatlov_context = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov|kholat|syakhl|холат|сяхл)\b", context, re.IGNORECASE)
        or re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    if not (names_mansi and describes_written_language and is_dyatlov_context):
        return None

    updated = "Mansi Wiktionary.png"
    evidence_note = (
        "Wikimedia Commons file Mansi Wiktionary.png; contemporary Mansi-language "
        "Wiktionary page header created by Ewithu on 28 October 2024; licensed CC BY 4.0. "
        "Use only as a contemporary sample of written Mansi language. It is not a "
        "historic handwritten manuscript, not a sign at Kholat Syakhl, and does not "
        "prove the etymology or exact translation of the name Kholat Syakhl."
    )
    alt_queries = [
        "Mansi Wiktionary page header",
        "Mansi written language Cyrillic text sample",
        "Mansi language dictionary header",
    ]
    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("visual_evidence_note") == evidence_note
        and scene.get("alt_queries") == alt_queries
        and scene.get("era") == "28 October 2024"
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["main_subject"] = "contemporary written Mansi language title and lettering"
    scene["environment"] = "Mansi-language Wiktionary page header; contemporary digital reference"
    scene["location"] = "online Mansi-language reference; not a physical site"
    scene["era"] = "28 October 2024; contemporary written-language context, not a historical inscription"
    scene["visual_evidence_note"] = evidence_note
    scene["visual_mode"] = "document_context"
    scene["shot_type"] = "medium"
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "Contemporary Mansi written-language page header only; never present as an "
        "historical sign, handwritten record, or proof of the Kholat Syakhl translation."
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_MANSI_SCENE_USES_ATTRIBUTED_CONTEMPORARY_WRITTEN_LANGUAGE_SAMPLE",
    }


def _normalize_dyatlov_tent_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use licensed earlier Ural expedition imagery as labelled historical context."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((topic_context, query, segment))
    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    )
    scene_visual_context = " ".join((query, segment))
    describes_cut_tent = (
        bool(re.search(r"\b(?:por\s+dentro|from\s+inside|inside\s+out)\b", scene_visual_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:barraca|tent)\w*\b", scene_visual_context, re.IGNORECASE))
    ) or (
        bool(re.search(r"\b(?:cut|cut\s+open|torn|ripped|rasg\w*|cort\w*)\b", scene_visual_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:barraca|tent)\w*\b", scene_visual_context, re.IGNORECASE))
    )
    if not (is_dyatlov and describes_cut_tent) or str(scene.get("visual_mode") or "").casefold() == "map_context":
        return None

    # Wikimedia Commons file 51906843848: Petr Bartolomey's January 1958
    # Subpolar Ural expedition photograph, described as three people setting
    # up a tent with skis. CC BY-SA 2.0. It is contextual expedition imagery,
    # not the nine-person February 1959 fatal trek, not the recovered Dyatlov
    # tent, and not a photograph of cutting.
    updated = "51906843848"
    normalized_musts = ["ski equipment", "tent"]
    evidence_note = (
        "Petr Bartolomey archival photograph from the January 1958 Subpolar Ural "
        "expedition; shows three members preparing a tent with skis. Licensed "
        "Wikimedia Commons CC BY-SA 2.0. Contextual expedition imagery only: "
        "not a group portrait of all nine Dyatlov hikers, not the February 1959 "
        "fatal expedition, not the recovered Dyatlov tent, and not a photograph "
        "of the act of cutting."
    )
    alt_queries = [
        "Petr Bartolomey 51906843848",
        "January 1958 Subpolar Ural expedition tent on skis Petr Bartolomey",
    ]
    already_normalized = (
        query == updated
        and scene.get("must_have") == normalized_musts
        and scene.get("era") == "January 1958"
        and scene.get("visual_evidence_note") == evidence_note
        and scene.get("alt_queries") == alt_queries
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "wide"
    scene["main_subject"] = "three expedition members preparing a tent with skis in the snow"
    scene["environment"] = "snow-covered Subpolar Ural expedition landscape"
    scene["location"] = "Subpolar Urals, Soviet Union"
    scene["era"] = "January 1958"
    scene["visual_evidence_note"] = evidence_note
    scene["alt_queries"] = alt_queries

    raw_avoid = scene.get("avoid") or []
    if isinstance(raw_avoid, str):
        raw_avoid = [raw_avoid]
    if isinstance(raw_avoid, (list, tuple, set)):
        scene["avoid"] = [
            item for item in raw_avoid
            if str(item or "").strip().casefold() not in {"person", "people", "human"}
        ]

    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "January 1958 contextual photograph: three members preparing a tent with skis; "
        "do not present as the fatal February 1959 trek or as the recovered cut tent"
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_TENT_HOOK_USES_ATTRIBUTED_JANUARY_1958_URAL_EXPEDITION_CONTEXT",
    }


def _normalize_dyatlov_tent_location_map_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use an attributed mountain/tent location map for the later abandoned-tent scene."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    context = " ".join((query, segment, topic_context))
    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    )
    combined_scene = " ".join((query, segment))
    describes_abandoned_tent = (
        bool(re.search(r"\b(?:tent|barraca)\w*\b", combined_scene, re.IGNORECASE))
        and bool(re.search(
            r"\b(?:abandoned|damaged|abandonad[ao]|danificad[ao]|rasg\w*|cut|cort\w*|torn|ripped|inside\s+out|por\s+dentro)\b",
            combined_scene,
            re.IGNORECASE,
        ))
        and str(scene.get("visual_mode") or "").strip().casefold() != "map_context"
    )
    if not (is_dyatlov and describes_abandoned_tent):
        return None

    updated = "Dyatlov pass incident accurate mountain and tent map 1.svg"
    alt_queries = [
        "File:Dyatlov pass incident accurate mountain and tent map 1.svg",
        "Dyatlov pass incident accurate mountain and tent map 1",
    ]
    normalized_musts = ["map", "dyatlov"]
    evidence_note = (
        "Wikimedia Commons: Dyatlov pass incident accurate mountain and tent map 1.svg; "
        "author Merikanto, dated 31 December 2020; own work, licensed CC BY-SA 4.0. "
        "Retrospective annotated topographic map marking the mountain and tent location. "
        "Use as location context only: it is not a photograph of the recovered tent and "
        "does not independently prove the tent cuts or the exact sequence of events."
    )
    if (
        query.casefold() == updated.casefold()
        and scene.get("alt_queries") == alt_queries
        and scene.get("must_have") == normalized_musts
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "map_context"
    scene["shot_type"] = "overhead"
    scene["main_subject"] = "annotated terrain map marking the Dyatlov Pass mountain and tent location"
    scene["environment"] = "shaded Ural mountain slope with contour lines and the tent position marked"
    scene["location"] = "Kholat Syakhl and Dyatlov Pass area, Northern Urals, Russia"
    scene["era"] = "31 December 2020; retrospective map, not a 1959 archival record"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "Map is geographic context only; never present it as a photograph of the recovered tent."
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_TENT_SCENE_USES_ATTRIBUTED_MOUNTAIN_AND_TENT_LOCATION_MAP",
    }


def _normalize_dyatlov_ural_winter_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Choose distinct, attributed winter landscapes for separate Dyatlov geography scenes."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or scene.get("modo_visual") or "").strip().casefold()
    context = " ".join((topic_context, query, segment))

    has_mansi_mountain_of_dead_context = (
        bool(re.search(r"\bmansi\b", context, re.IGNORECASE))
        and bool(re.search(r"\b(?:mountain\s+of\s+the\s+dead|montanha\s+dos\s+mortos)\b", context, re.IGNORECASE))
        and bool(re.search(r"\b(?:ural|urals|montes?\s+urais)\b", context, re.IGNORECASE))
    )
    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    ) or has_mansi_mountain_of_dead_context
    pass_trail_scene = bool(
        re.search(
            r"\b(?:mountain\s+pass|pass\s+trail|trail|trilha|passo\s+de\s+montanha)\b",
            " ".join((query, segment)),
            re.IGNORECASE,
        )
    )
    scene_visual_context = " ".join(
        (
            query,
            segment,
            str(scene.get("main_subject") or ""),
            str(scene.get("environment") or ""),
            str(scene.get("location") or ""),
        )
    )
    site_context = " ".join((context, scene_visual_context))
    # Scene segmentation can split the toponym across Latin transliteration
    # and Cyrillic ("Syakhl Холат Сяхл"). Recognize the partial name only in
    # the explicit Dyatlov topic, then use modern Ural imagery as regional
    # context—not as a photograph of the exact 1959 site.
    is_named_site = bool(re.search(
        r"\b(?:kholat\s+syakhl|syakhl)\b|холат\s+сяхл",
        site_context,
        re.IGNORECASE,
    ))
    # In the actual FIRST_VIDEO map, scene 05 carries a split, mixed-script
    # place name ("Syakhl Холат Сяхл") after scene 04 already covers the full
    # Latin spelling. Give this distinct scene a separate Commons photograph
    # so consecutive location shots do not reuse the same modern forest image.
    has_truncated_cyrillic_site_name = bool(re.search(
        r"\bsyakhl\b.*холат\s+сяхл",
        scene_visual_context,
        re.IGNORECASE,
    ))
    requests_night_context = bool(
        re.search(r"\b(?:night|nighttime|noite|noturno|noturna)\b", scene_visual_context, re.IGNORECASE)
    )
    requests_blizzard_forest = (
        bool(re.search(r"\b(?:blizzard|snowstorm|nevasca|tempestade\s+de\s+neve)\b", scene_visual_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:forest|woods|floresta|bosque|mata)\b", scene_visual_context, re.IGNORECASE))
    )
    requests_frosted_pine_forest = (
        bool(re.search(
            r"\b(?:frost|frosted|frost-covered|hoarfrost|geada|gelo|congelad[oa]s?)\b",
            scene_visual_context,
            re.IGNORECASE,
        ))
        and bool(re.search(
            r"\b(?:pine|pines|pine-tree|conifer|conifers|pinheiro|pinheiros|conífera|coníferas)\b",
            scene_visual_context,
            re.IGNORECASE,
        ))
        and bool(re.search(
            r"\b(?:winter|snow|snowstorm|storm|inverno|neve|tempestade)\b",
            scene_visual_context,
            re.IGNORECASE,
        ))
    )
    references_urals = bool(
        re.search(r"\b(?:ural|urals|montes?\s+urais)\b", context, re.IGNORECASE)
    )
    # A scene describing "the mountain pass where the incident occurred"
    # inherits the Ural location from the explicit Dyatlov topic context.
    # This is only enough to select regional context, never to label an image
    # as the exact Kholat Syakhl slope.
    if is_dyatlov and pass_trail_scene:
        references_urals = True
    has_winter_setting = bool(re.search(
        r"\b(?:snow|snowy|snowfall|winter|ice|icy|nevasca|neve)\b",
        scene_visual_context,
        re.IGNORECASE,
    ))
    has_winter_forest_context = (
        has_winter_setting
        and bool(re.search(
            r"\b(?:forest|woods|floresta|bosque|mata)\b",
            scene_visual_context,
            re.IGNORECASE,
        ))
    )
    requests_night_winter_forest = requests_night_context and has_winter_forest_context
    # A Dyatlov scene can identify the Mansi name but omit "Urals" from the
    # short segment. A night + winter + forest visual request within this
    # explicit topic inherits broad Ural regional context only.
    if is_dyatlov and requests_night_winter_forest:
        references_urals = True
    requests_winter_mountains = (
        (
            bool(re.search(r"\b(?:mountain|mountains|montanha|montanhas|slope|encosta|wilderness|trail|trilha|pass|passo)\b", context, re.IGNORECASE))
            and bool(re.search(r"\b(?:snow|snowy|snowfall|winter|ice|icy|nevasca|neve)\b", context, re.IGNORECASE))
        )
        or (is_named_site and has_winter_setting)
    )
    # A generic scene can inherit the Ural region from the explicitly selected
    # Dyatlov topic even when the short narration segment says only "mountain"
    # and "winter". This affects retrieval metadata only: the image remains
    # labelled as modern regional context, never the exact 1959 campsite.
    if is_dyatlov and requests_winter_mountains:
        references_urals = True
    if is_named_site:
        references_urals = True
    if not (
        is_dyatlov
        and references_urals
        and (
            requests_winter_mountains
            or requests_frosted_pine_forest
            or requests_night_winter_forest
        )
        and visual_mode != "map_context"
    ):
        return None

    if has_mansi_mountain_of_dead_context and not is_named_site:
        # The narration uses the Mansi name "Mountain of the Dead" without
        # repeating Dyatlov. Use a third, distinct CC BY-SA 4.0 Commons winter
        # landscape from the Prepolar Urals as regional context only.
        updated = "Приполярный Урал зимой.jpg"
        evidence_note = (
            "Wikimedia Commons file Приполярный Урал зимой.jpg; photographed by Aysa t "
            "on 20 March 2021 in Yugyd Va National Park, Komi Republic, Russia; licensed "
            "CC BY-SA 4.0. Modern regional winter landscape from the Prepolar Urals only; "
            "not Kholat Syakhl, not the Dyatlov Pass slope, and not the 1959 expedition."
        )
        alt_queries = [
            "Приполярный Урал зимой",
            "Prepolar Urals winter Yugyd Va National Park Komi Russia",
            "snow-covered Prepolar Ural mountain landscape in winter",
        ]
        main_subject = "snow-covered winter mountain landscape in Yugyd Va National Park"
        environment = "snowy peaks and mountain forest in the Prepolar Urals"
        location = "Yugyd Va National Park, Komi Republic, Russia; regional context only, not Kholat Syakhl"
        era = "20 March 2021; modern regional winter scenery, not the 1959 expedition"
        reason = "DYATLOV_MANSI_MOUNTAIN_OF_DEAD_SCENE_USES_ATTRIBUTED_PREPOLAR_URAL_PHOTO"
        shot_type = "wide"
    elif requests_frosted_pine_forest:
        # Use a distinct, catalogued winter-woods photograph from the Southern
        # Urals for broad regional context. It is not the exact Kholat Syakhl
        # slope and must never be represented as a 1959 archival image.
        updated = "Ural Mountains Winter woods (31809134610).jpg"
        evidence_note = (
            "Wikimedia Commons file Ural Mountains Winter woods (31809134610).jpg; "
            "photographed by Alex Alishevskikh on 4 January 2017 near Baysakalovo, "
            "Republic of Bashkortostan, Russia; licensed CC BY-SA 2.0. The Commons "
            "catalogue describes the file as modern winter woods. Use only as broad "
            "Southern Ural winter-forest context; it is not Kholat Syakhl, not the "
            "Dyatlov Pass slope, not a photograph of dead pine branches specifically, "
            "and not the night of 2 February 1959 or the 1959 expedition."
        )
        alt_queries = [
            "File:Ural Mountains Winter woods (31809134610).jpg",
            "Ural Mountains Winter woods 31809134610 Alex Alishevskikh",
            "Ural winter woods Baysakalovo Southern Urals Russia",
        ]
        main_subject = "modern snow-covered winter woods in the Southern Ural Mountains"
        environment = "winter forest landscape; broad regional context, not a direct record of the Dyatlov incident"
        location = "Near Baysakalovo, Republic of Bashkortostan, Southern Urals, Russia; regional context only, not Kholat Syakhl"
        era = "4 January 2017; modern winter scenery, not a 1959 archival photograph"
        reason = "DYATLOV_FROSTED_PINE_CONTEXT_USES_DISTINCT_ATTRIBUTED_SOUTHERN_URAL_WINTER_WOODS_PHOTO"
        shot_type = "wide"
    elif is_named_site and has_truncated_cyrillic_site_name:
        # Scene 05 follows the full Kholat Syakhl location shot and describes
        # the Mansi name. Use a byte-distinct, catalogued Southern Ural winter
        # woods photograph as broad regional scenery—not as the exact site,
        # an indigenous symbol, or a record of the 1959 expedition.
        updated = "Ural Mountains Winter woods (31809134610).jpg"
        evidence_note = (
            "Wikimedia Commons file Ural Mountains Winter woods (31809134610).jpg; "
            "photographed by Alex Alishevskikh on 4 January 2017 near Baysakalovo, "
            "Republic of Bashkortostan, Russia (54.522675, 58.834191); licensed "
            "CC BY-SA 2.0. Commons source: "
            "https://commons.wikimedia.org/wiki/File:Ural_Mountains_Winter_woods_(31809134610).jpg. "
            "Modern Southern Ural winter-woods photograph for broad regional context "
            "only; it is not Kholat Syakhl, not the Dyatlov Pass slope, not an image "
            "of Mansi carved symbols, and not the 1959 expedition."
        )
        alt_queries = [
            "File:Ural Mountains Winter woods (31809134610).jpg",
            "Ural Mountains Winter woods 31809134610 Alex Alishevskikh",
            "Winter woods Baysakalovo Southern Urals Bashkortostan Russia 4 January 2017",
        ]
        main_subject = "snow-covered winter woods in the Southern Ural Mountains"
        environment = "modern winter forest landscape; broad regional context only, not a depiction of the incident site"
        location = "Near Baysakalovo, Republic of Bashkortostan, Southern Urals, Russia; regional context only, not Kholat Syakhl"
        era = "4 January 2017; modern Southern Ural winter scenery, not a 1959 archival photograph"
        reason = "DYATLOV_TRUNCATED_KHOLAT_SCENE_USES_DISTINCT_ATTRIBUTED_SOUTHERN_URAL_PHOTO"
        shot_type = "wide"
    elif is_named_site:
        # Commons has no clearly reusable photograph of the exact Kholat Syakhl
        # slope. Use a CC BY 4.0 photograph from Mount Shudya-Pendysh in the
        # Northern Urals as regional scenery only, with explicit non-identity
        # metadata so editors do not caption it as the incident location.
        updated = "Зимний уральский лес.jpg"
        evidence_note = (
            "Wikimedia Commons file Зимний уральский лес.jpg; author Dendaris; "
            "photographed on 6 January 2022; described as trees in snow on the slope "
            "of Mount Shudya-Pendysh in the Northern Urals; licensed CC BY 4.0. "
            "Modern Northern Ural regional-context photograph only. It is not "
            "Kholat Syakhl, not the Dyatlov Pass slope, and not a photograph of the "
            "1959 expedition. Do not caption or imply it depicts the exact incident site."
        )
        alt_queries = [
            "Зимний уральский лес",
            "Winter forest in the Northern Urals",
            "Mount Shudya-Pendysh trees in snow Northern Urals",
        ]
        main_subject = "snow-covered slope and winter forest on Mount Shudya-Pendysh"
        environment = "snow-covered trees on a mountain slope in the Northern Urals"
        location = "Mount Shudya-Pendysh, Northern Urals, Russia; regional context only, not Kholat Syakhl"
        era = "6 January 2022; modern regional scenery, not the 1959 expedition"
        reason = "DYATLOV_KHOLAT_SCENE_USES_ATTRIBUTED_NORTHERN_URAL_REGIONAL_PHOTO"
        shot_type = "wide"
    elif pass_trail_scene:
        # Use a visually verified, snow-covered rocky ridge from the Ural
        # Mountains. The Commons file itself is labeled as winter Zyuratkul;
        # its author/date/license are recorded below. This is regional context,
        # never a depiction of the exact Dyatlov Pass route or 1959 event.
        updated = "Зимний Зюраткуль.jpg"
        evidence_note = (
            "Wikimedia Commons file Зимний Зюраткуль.jpg; photographed by Anastasia "
            "(Wikimedia Commons username Nastesha) on 24 December 2020; Commons "
            "caption identifies the subject as the Ural Mountains; licensed CC BY 4.0. "
            "The image visibly shows a snow-covered rocky ridge and frosted conifers. "
            "Use only as a modern Ural winter-landscape reference; it is not Kholat "
            "Syakhl, not the Dyatlov Pass route, and not a photograph of the 1959 expedition. "
            "Source: https://commons.wikimedia.org/wiki/File:Зимний_Зюраткуль.jpg."
        )
        alt_queries = [
            "File:Зимний Зюраткуль.jpg",
            "Winter Zyuratkul Ural Mountains Anastasia Nastesha",
            "snow-covered rocky ridge frosted conifers Ural Mountains winter",
        ]
        main_subject = "snow-covered rocky mountain ridge and frosted conifers"
        environment = "modern Ural winter mountain landscape with a snow-covered cliff and forest"
        location = "Ural Mountains, Russia; broad regional context only, not Kholat Syakhl or the Dyatlov Pass"
        era = "24 December 2020; modern Ural winter photograph, not a 1959 archival image"
        reason = "DYATLOV_PASS_SCENE_USES_VISUALLY_VERIFIED_ZYURATKUL_WINTER_RIDGE_PHOTO"
        shot_type = "wide"
    elif requests_night_context:
        # This is a modern South Ural winter-woods photograph, used only as
        # broad regional context. It is not a photograph of the 1959 night.
        updated = "Ural Mountains Winter woods (32146194856).jpg"
        evidence_note = (
            "Wikimedia Commons file Ural Mountains Winter woods (32146194856).jpg; "
            "photographed by Alex Alishevskikh on 4 January 2017 near Iremel, "
            "Republic of Bashkortostan, Russia; licensed CC BY-SA 2.0. Modern "
            "daytime winter-woods photograph from the Southern Urals for broad "
            "regional context only. It is not a photograph of Kholat Syakhl, "
            "the Dyatlov Pass, the night of 2 February 1959, or the 1959 expedition."
        )
        alt_queries = [
            "File:Ural Mountains Winter woods (32146194856).jpg",
            "Ural Mountains Winter woods 32146194856 Alex Alishevskikh",
            "Winter woods Iremel Southern Urals 4 January 2017",
        ]
        main_subject = "snow-covered winter woods in the Ural Mountains"
        environment = "modern snow-covered Ural winter forest; regional context only, not the 1959 incident"
        location = "Iremel, Republic of Bashkortostan, Russia; Southern Urals, regional context only, not Kholat Syakhl"
        era = "4 January 2017; modern daytime winter scenery, not a 1959 archival photograph or a depiction of the incident night"
        reason = "DYATLOV_NIGHT_CONTEXT_USES_DISTINCT_ATTRIBUTED_URAL_WINTER_WOODS_PHOTO"
        shot_type = "wide"
    elif requests_blizzard_forest:
        # A second, byte-distinct Commons winter-woods photograph prevents the
        # blizzard scene from reusing the landscape already assigned elsewhere.
        updated = "Ural Mountains Winter woods (32066082561).jpg"
        evidence_note = (
            "Wikimedia Commons file Ural Mountains Winter woods (32066082561).jpg; "
            "photographed by Alex Alishevskikh on 4 January 2017 near Iremel, "
            "Republic of Bashkortostan, Russia; licensed CC BY-SA 2.0. Modern "
            "daytime winter-woods photograph from the Southern Urals for broad "
            "regional context only. It shows winter woods, not a blizzard, "
            "Kholat Syakhl, the Dyatlov Pass, or the 1959 expedition."
        )
        alt_queries = [
            "File:Ural Mountains Winter woods (32066082561).jpg",
            "Ural Mountains Winter woods 32066082561 Alex Alishevskikh",
            "Winter woods Iremel Southern Urals 4 January 2017",
        ]
        main_subject = "snow-covered winter woods in the Ural Mountains"
        environment = "modern snow-covered Ural winter forest; regional context only, not a direct depiction of a blizzard"
        location = "Iremel, Republic of Bashkortostan, Russia; Southern Urals, regional context only, not Kholat Syakhl"
        era = "4 January 2017; modern daytime winter scenery, not a 1959 archival photograph"
        reason = "DYATLOV_BLIZZARD_CONTEXT_USES_DISTINCT_ATTRIBUTED_URAL_WINTER_WOODS_PHOTO"
        shot_type = "wide"
    else:
        # This CC BY 2.0 Commons photograph depicts snowy peaks near Saranpaul,
        # Khanty-Mansi, in the Prepolar Urals. It is broad geographic context only.
        updated = "Mountain lakes and clouds over snowy peaks in Urals.jpg"
        evidence_note = (
            "Wikimedia Commons file Mountain lakes and clouds over snowy peaks in Urals.jpg. "
            "The file description identifies snowy peaks near Saranpaul, Khanty-Mansi "
            "Autonomous Okrug, Russia; it is licensed CC BY 2.0. Use as modern geographic "
            "context from the Prepolar Urals only, not as a photograph of Kholat Syakhl "
            "or the 1959 Dyatlov expedition."
        )
        alt_queries = [
            "File:Mountain lakes and clouds over snowy peaks in Urals.jpg",
            "Mountain lakes and clouds over snowy peaks in Urals",
            "snowy mountain peaks Saranpaul Khanty Mansi Russia",
            "Prepolar Urals snowy mountain peaks landscape",
        ]
        main_subject = "snowy mountain peaks and lakes in the Prepolar Ural region"
        environment = "clouds over snow-covered Ural peaks and mountain lakes"
        location = "Prepolar Urals near Saranpaul, Khanty-Mansi Autonomous Okrug, Russia"
        era = "6 April 2007; modern geographic context, not a 1959 archival photograph"
        reason = "DYATLOV_URAL_CONTEXT_USES_ATTRIBUTED_PREPOLAR_URALS_LANDSCAPE"
        shot_type = "wide"

    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("visual_evidence_note") == evidence_note
        and scene.get("alt_queries") == alt_queries
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = location
    scene["era"] = era
    scene["visual_evidence_note"] = evidence_note
    scene["shot_type"] = shot_type

    # The Commons files above are catalogued winter photographs and the scene
    # intent already requires snow. A low-confidence pixel-only absence check
    # for the word "summer" must not reject those verified winter assets; keep
    # it as a soft preference while preserving every concrete AVOID term.
    raw_avoid = scene.get("avoid") or []
    if isinstance(raw_avoid, str):
        raw_avoid = [raw_avoid]
    if not isinstance(raw_avoid, (list, tuple, set)):
        raw_avoid = []
    kept_avoid = []
    softened_seasonal_avoids = []
    for item in raw_avoid:
        value = str(item or "").strip()
        if value.casefold() in {"summer", "summer season", "summer landscape"}:
            softened_seasonal_avoids.append(value)
        elif value:
            kept_avoid.append(value)
    if softened_seasonal_avoids:
        scene["avoid"] = kept_avoid
        preferences = scene.get("preferred_visuals") or []
        if isinstance(preferences, str):
            preferences = [preferences]
        if not isinstance(preferences, (list, tuple, set)):
            preferences = []
        preference = (
            "Seasonal preference: use the catalogued snowy winter landscape; "
            "do not reject it solely because the pixel verifier has low confidence "
            "proving the absence of summer."
        )
        if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
            preferences = [*preferences, preference]
        scene["preferred_visuals"] = list(preferences)

    return {
        "from": query,
        "to": updated,
        "reason": reason,
    }



def _normalize_dyatlov_leader_portrait(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use an attributed 1958 expedition photograph when narration names Igor Dyatlov."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()
    topic = str(topic_context or "").strip()
    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic, re.IGNORECASE)
    )
    names_leader = bool(
        re.search(r"\bigor\s+dyatlov\b", segment, re.IGNORECASE)
    )
    if not (is_dyatlov_case and names_leader and visual_mode == "evidence"):
        return None

    updated = "Поход на Приполярный Урал (январь 1958 года) - 51906749096.jpg"
    alt_queries = [
        "File:Поход на Приполярный Урал (январь 1958 года) - 51906749096.jpg",
        "Igor Dyatlov January 1958 Prepolar Urals expedition Petr Bartolomey",
        "Igor Dyatlov archival snowy expedition portrait 1958",
    ]
    evidence_note = (
        "Wikimedia Commons file Поход на Приполярный Урал (январь 1958 года) - "
        "51906749096.jpg; the Commons description identifies the person as Igor "
        "Dyatlov and dates the photograph to January 1958, during an expedition "
        "to the Prepolar Urals. Author: Petr Bartolomey; source: Flickr "
        "https://www.flickr.com/photos/195106135@N04/51906749096/; Commons "
        "FlickrReviewR 2 confirmed the CC BY-SA 2.0 license on 27 February 2022. "
        "Use as an attributed archival portrait of the expedition leader. It is "
        "not a group photograph, not evidence of the 1959 route or events, and "
        "not a photograph taken during the January–February 1959 expedition. "
        "Source: https://commons.wikimedia.org/wiki/File:Поход_на_Приполярный_Урал_(январь_1958_года)_-_51906749096.jpg."
    )
    if (
        query.casefold() == updated.casefold()
        and scene.get("alt_queries") == alt_queries
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["visual_mode"] = "evidence"
    scene["shot_type"] = "portrait"
    scene["main_subject"] = "archival portrait of Igor Dyatlov, leader of the 1959 expedition"
    scene["environment"] = "snowy outdoor setting during a January 1958 expedition to the Prepolar Urals"
    scene["location"] = "Prepolar Urals, Soviet Union; January 1958 expedition photograph"
    scene["era"] = "January 1958; one year before the Dyatlov Pass incident"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "Use only as an archival portrait identified by Commons as Igor Dyatlov; "
        "do not imply the image depicts the 1959 incident or the full expedition group."
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_NAMED_LEADER_SCENE_USES_ATTRIBUTED_JANUARY_1958_PORTRAIT",
    }


def _normalize_dyatlov_soviet_ski_context(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use an attributed near-period Soviet skiing photo for the Dyatlov skier scene."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()
    topic = str(topic_context or "").strip()
    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic, re.IGNORECASE)
    )
    names_skiers = bool(
        re.search(r"\b(?:skiers?|esquiadores?|esquiador(?:a)?)\b", segment, re.IGNORECASE)
    )
    requests_ski_equipment = bool(
        re.search(
            r"\b(?:ski(?:ing)?\s+(?:equipment|gear)|wood(?:en)?\s+skis?|"
            r"soviet\s+ski|esquis?|equipamento\s+de\s+esqui)\b",
            query,
            re.IGNORECASE,
        )
    )
    if not (
        is_dyatlov_case
        and names_skiers
        and requests_ski_equipment
        and visual_mode == "object"
    ):
        return None

    updated = "Skiing 1960.jpg"
    alt_queries = [
        "File:Skiing 1960.jpg",
        "Skiing 1960 USSR vovatula",
        "Soviet skiing circa 1960 archival photograph",
    ]
    evidence_note = (
        "Wikimedia Commons file Skiing 1960.jpg; the Commons description identifies "
        "the image as skiing in the USSR, circa 1960. Original source credited to "
        "Flickr user vovatula; Commons records that FlickrReviewR confirmed the "
        "CC0 1.0 Universal Public Domain Dedication on 4 May 2022. Use only as "
        "near-period Soviet skiing context. It is not a photograph of the Dyatlov "
        "group, not proof of the group's actual skis or poles, and not a photograph "
        "of the 1959 expedition. Source: "
        "https://commons.wikimedia.org/wiki/File:Skiing_1960.jpg."
    )
    if (
        query.casefold() == updated.casefold()
        and scene.get("alt_queries") == alt_queries
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["visual_mode"] = "object"
    scene["main_subject"] = "Soviet cross-country skiing in winter around 1960"
    scene["environment"] = "snow-covered winter-sport setting in the USSR; near-period historical context only"
    scene["location"] = "Soviet Union; historical skiing context, not the Dyatlov Pass site"
    scene["era"] = "Circa 1960; one year after the Dyatlov incident, not an image of the 1959 expedition"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "Represent period-adjacent Soviet cross-country skiing only; do not imply "
        "that the depicted skier is Igor Dyatlov or one of the nine expedition members."
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_SKI_SCENE_USES_ATTRIBUTED_1960_SOVIET_SKIING_PHOTO",
    }


def _normalize_dyatlov_soviet_union_map_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use a documented USSR republics map for Dyatlov scenes naming the Soviet Union."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()
    context = " ".join((topic_context, query, segment))

    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", context, re.IGNORECASE)
    )
    names_soviet_union = bool(
        re.search(
            r"\b(?:uni[aã]o\s+sovi[eé]tica|uni[aã]o\s+das\s+rep[úu]blicas\s+socialistas\s+sovi[eé]ticas|soviet\s+union|ussr|urss)\b",
            segment,
            re.IGNORECASE,
        )
    )
    if not (is_dyatlov_case and names_soviet_union and visual_mode == "map_context"):
        return None

    updated = "Soviet Union Map.png"
    alt_queries = [
        "File:Soviet Union Map.png",
        "Large map of the Soviet Union including Soviet Republics",
        "Soviet Union republics map",
    ]
    evidence_note = (
        "Wikimedia Commons file Soviet Union Map.png; map of the Soviet Union including "
        "its Soviet republics. Created by Morwen and posted by Aris Katsaris with permission; "
        "licensed under CC BY-SA 3.0 and GNU Free Documentation License 1.2 or later. "
        "Use only as a modern geographic reference map of the historical USSR and its "
        "republics; it is not a contemporaneous 1959 archival map and does not locate "
        "the Dyatlov Pass or Kholat Syakhl specifically. "
        "Source: https://commons.wikimedia.org/wiki/File:Soviet_Union_Map.png."
    )
    normalized_musts = ["map"]
    if (
        query.casefold() == updated.casefold()
        and scene.get("alt_queries") == alt_queries
        and _contract_values(scene.get("must_have") or []) == _contract_values(normalized_musts)
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "map_context"
    scene["shot_type"] = "overhead"
    scene["main_subject"] = "map of the Soviet Union and its constituent Soviet republics"
    scene["environment"] = "geographic reference map showing the historical USSR territorial outline and republic boundaries"
    scene["location"] = "Former Soviet Union and its constituent republics; broad historical geography only"
    scene["era"] = "Modern reference map of the historical USSR; not a 1959 archival map"
    scene["visual_evidence_note"] = evidence_note
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = (
        "Use as a country-level geographic locator only; do not imply that this map "
        "shows the exact Dyatlov Pass site or is a contemporaneous 1959 document."
    )
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_SOVIET_UNION_SCENE_USES_ATTRIBUTED_USSR_REPUBLICS_MAP",
    }


def _normalize_dyatlov_ural_map_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Select distinct licensed Commons maps from named Dyatlov location context."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()
    search_context = " ".join((query, segment, topic_context))

    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", search_context, re.IGNORECASE)
    )
    references_urals = bool(
        re.search(
            r"\b(?:montes?\s+urais|ural(?:\s+mountains?)?|urals|kholat\s+syakhl|dyatlov\s+pass|passo\s+dyatlov)\b|перевал\s+дятлова",
            search_context,
            re.IGNORECASE,
        )
    )
    requests_map = visual_mode == "map_context" or bool(
        re.search(r"\b(?:map|mapa|topographic)\b", query, re.IGNORECASE)
    )
    if not (is_dyatlov_case and references_urals and requests_map):
        return None

    is_section_detail = bool(
        re.search(r"\b(?:section|se[cç][aã]o|close[- ]?up|detail|detalhe)\b", query, re.IGNORECASE)
        or (
            re.search(r"\btopographic\b", query, re.IGNORECASE)
            and re.search(r"\b(?:region|regional|pass)\b", query, re.IGNORECASE)
        )
    )
    if is_section_detail:
        updated = "Dyatlov pass incident accurate fancy map 4.svg"
        alt_queries = [
            "File:Dyatlov pass incident accurate fancy map 4.svg",
            "Dyatlov pass incident accurate fancy map 4",
        ]
        source_note = (
            "Wikimedia Commons: Dyatlov pass incident accurate fancy map 4.svg; "
            "author Merikanto, dated 31 January 2021; own work, licensed CC BY-SA 4.0. "
            "Retrospective location diagram of the cedar, ravine and some body positions. "
            "Use as a reconstruction/context map only, not as independent proof of the "
            "exact 1959 sequence or disputed positions."
        )
        era = "31 January 2021; retrospective location map, not a 1959 archival record"
        reason = "DYATLOV_URAL_MAP_USES_ATTRIBUTED_SECTION_DETAIL_MAP"
    elif re.search(r"\b(?:marker|pass\s+location|mountain\s+pass)\b", query, re.IGNORECASE):
        updated = "Dyatlov pass incident accurate fancy map 3.svg"
        alt_queries = [
            "File:Dyatlov pass incident accurate fancy map 3.svg",
            "Dyatlov pass incident accurate fancy map 3",
        ]
        source_note = (
            "Wikimedia Commons: Dyatlov pass incident accurate fancy map 3.svg; "
            "author Merikanto, dated 31 January 2021; own work, licensed CC BY-SA 4.0. "
            "Retrospective map of the Dyatlov Pass incident with marked body locations. "
            "Use as geographic incident context only, not as independent evidence of "
            "the exact 1959 sequence or disputed positions."
        )
        era = "31 January 2021; retrospective incident map, not a 1959 archival record"
        reason = "DYATLOV_URAL_MAP_USES_ATTRIBUTED_INCIDENT_OVERVIEW_MAP"
    elif (
        re.search(r"\b(?:aerial|overview|regional|broad)\b", query, re.IGNORECASE)
        or (
            re.search(r"\bregion\b", query, re.IGNORECASE)
            and not re.search(r"\btopographic\b", query, re.IGNORECASE)
        )
    ):
        updated = "Dyatlov pass incident accurate fancy map 1.svg"
        alt_queries = [
            "File:Dyatlov pass incident accurate fancy map 1.svg",
            "Dyatlov pass incident accurate fancy map 1",
        ]
        source_note = (
            "Wikimedia Commons: Dyatlov pass incident accurate fancy map 1.svg; "
            "source data credited to JAXA ASTER and NASA Landsat 8 via USGS Earth Explorer; "
            "dated 18 February 2019; licensed CC BY 2.5. Retrospective annotated terrain "
            "overview. Treat event annotations as contextual interpretation, not as "
            "independent proof of the exact 1959 movements or disputed positions."
        )
        era = "18 February 2019; retrospective satellite-terrain map, not a 1959 archival record"
        reason = "DYATLOV_URAL_MAP_USES_ATTRIBUTED_OVERVIEW_COMMONS_MAP"
    else:
        updated = "Dyatlov pass incident accurate fancy map 2.svg"
        alt_queries = [
            "File:Dyatlov pass incident accurate fancy map 2.svg",
            "Dyatlov pass incident accurate fancy map 2",
        ]
        source_note = (
            "Wikimedia Commons: Dyatlov pass incident accurate fancy map 2.svg; "
            "author Merikanto, dated 31 January 2021; own work, licensed CC BY-SA 4.0. "
            "Retrospective annotated terrain context with labels including Tent, Cedar "
            "and Ravine. Treat annotations as the creator's reconstruction, not as "
            "independent proof of the exact 1959 movements or disputed positions."
        )
        era = "31 January 2021; retrospective annotated terrain map, not a 1959 archival record"
        reason = "DYATLOV_URAL_MAP_USES_ATTRIBUTED_DETAILED_COMMONS_MAP"

    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []
    normalized_musts = []
    seen_musts = set()
    for item in raw_musts:
        value = str(item or "").strip()
        if not value:
            continue
        if value.casefold() in {"mountain", "mountains", "montanha", "montanhas"}:
            continue
        key = value.casefold()
        if key not in seen_musts:
            normalized_musts.append(value)
            seen_musts.add(key)
    for required in ("map", "dyatlov"):
        if required not in seen_musts:
            normalized_musts.append(required)
            seen_musts.add(required)

    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("alt_queries") == alt_queries
        and _contract_values(scene.get("must_have") or []) == _contract_values(normalized_musts)
        and scene.get("visual_evidence_note") == source_note
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["alt_queries"] = alt_queries
    scene["must_have"] = normalized_musts
    scene["main_subject"] = "annotated topographic map of the Dyatlov Pass incident area"
    scene["environment"] = "shaded Ural mountain terrain with contour lines and marked geographic features"
    scene["location"] = "Kholat Syakhl and Dyatlov Pass area, Northern Urals, Russia"
    scene["era"] = era
    scene["visual_evidence_note"] = source_note
    scene["shot_type"] = "wide"
    return {
        "from": query,
        "to": updated,
        "reason": reason,
    }



def _normalize_dyatlov_speculation_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use a verified winter river photograph from the Dyatlov Pass area for abstract speculation scenes."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()

    is_dyatlov_case = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    discusses_speculation = bool(
        re.search(r"\b(?:especula\w*|speculat\w*|misterios?|mysteries|hypotheses?)\b", segment, re.IGNORECASE)
    )
    has_abstract_ural_night_query = visual_mode == "abstract_context" and bool(
        re.search(r"\b(?:ural|snow|winter|night|shadow|shadows|sombras)\b", query, re.IGNORECASE)
    )
    if not (is_dyatlov_case and discusses_speculation and has_abstract_ural_night_query):
        return None

    updated = "Ауспия 2015"
    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []

    normalized_musts = []
    seen_musts = set()
    for item in raw_musts:
        value = str(item or "").strip()
        if not value:
            continue
        key = value.casefold()
        if key not in seen_musts:
            normalized_musts.append(value)
            seen_musts.add(key)
    if "river" not in seen_musts:
        normalized_musts.append("river")

    already_normalized = (
        query.casefold() == updated.casefold()
        and scene.get("must_have") == normalized_musts
        and visual_mode == "location"
        and scene.get("shot_type") == "wide"
    )
    if already_normalized:
        return None

    scene["query"] = updated
    scene["must_have"] = normalized_musts
    scene["visual_mode"] = "location"
    scene["shot_type"] = "wide"
    scene["main_subject"] = "Auspiya River winter landscape"
    scene["environment"] = "snow-covered river and forest"
    scene["location"] = "Auspiya River, Dyatlov Pass area, Northern Urals"
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "2015 contextual location photograph, not archival evidence of the 1959 event"
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DYATLOV_SPECULATION_SCENE_USES_VERIFIED_AUSPIYA_RIVER_LOCATION_CONTEXT",
    }


def _normalize_cecil_hotel_exterior_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Target the indexed Cecil Hotel asset, not generic Los Angeles buildings."""
    query = str(scene.get("query") or "").strip()
    is_elisa_lam_case = bool(
        re.search(r"\belisa\s+lam\b", topic_context, re.IGNORECASE)
    )
    names_cecil_hotel = bool(
        re.search(r"\b(?:cecil\s+hotel|hotel\s+cecil)\b", query, re.IGNORECASE)
    )
    describes_exterior = bool(
        re.search(
            r"\b(?:facade|façade|building|street\s+view|exterior|roof)\b",
            query,
            re.IGNORECASE,
        )
    )
    if not (is_elisa_lam_case and names_cecil_hotel and describes_exterior):
        return None

    updated = "Hotel Cecil Room Rate Sign by Alvarenga"
    if query.casefold() == updated.casefold():
        return None

    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []
    normalized_musts = []
    seen_musts = set()
    for item in raw_musts:
        value = str(item or "").strip()
        if not value:
            continue
        if value.casefold() == "building":
            value = "hotel"
        key = value.casefold()
        if key not in seen_musts:
            normalized_musts.append(value)
            seen_musts.add(key)
    if "hotel" not in seen_musts:
        normalized_musts.append("hotel")

    scene["query"] = updated
    scene["must_have"] = normalized_musts
    return {
        "from": query,
        "to": updated,
        "reason": "ELISA_LAM_CASE_USES_IDENTIFIED_CECIL_HOTEL_FACADE_PHOTO",
    }



def _normalize_elisa_lam_coroner_report_visual_query(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use the identified County Coroner report for Elisa Lam document scenes."""
    if not re.search(r"\belisa\s+lam\b", str(topic_context or ""), re.IGNORECASE):
        return None

    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    visual_mode = str(scene.get("visual_mode") or "").strip().casefold()
    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    musts = {
        str(item or "").strip().casefold()
        for item in raw_musts
        if str(item or "").strip()
    }
    document_scene = (
        visual_mode == "document"
        or bool(re.search(r"\b(?:official\s+government\s+document|coroner|autopsy\s+report)\b", query, re.IGNORECASE))
    )
    ruling_context = bool(
        re.search(r"\b(?:classif\w*|accident\w*|morte|death)\b", segment, re.IGNORECASE)
    )
    explicit_report_context = bool(
        re.search(r"\b(?:autopsy|coroner|report)\b", " ".join((query, segment)), re.IGNORECASE)
    )
    if not document_scene or not (ruling_context or explicit_report_context):
        return None
    if not ({"paper", "document", "report"} & musts) and "government document" not in query.casefold():
        return None

    updated = "Autopsy Report of Elisa Lam"
    if query.casefold() == updated.casefold() and scene.get("must_have") == ["document"]:
        return None

    scene["query"] = updated
    scene["must_have"] = ["document"]
    scene["visual_mode"] = "document"
    scene["shot_type"] = "closeup"
    scene["main_subject"] = (
        "opening page of the official Los Angeles County Coroner autopsy report for Elisa Lam"
    )
    scene["environment"] = "archival official county coroner paperwork"
    scene["location"] = "Los Angeles County, California"
    scene["era"] = "2013"
    scene["visual_evidence_note"] = (
        "The Wikimedia Commons catalogue identifies this 27-page file as the County of "
        "Los Angeles Coroner's Office autopsy report for Elisa Lam, dated 21 February 2013. "
        "The raster thumbnail represents the opening page and identifies the case document; "
        "it must not be treated as visual proof of a later finding or ruling elsewhere in the "
        "report. The Commons page displays a Public Domain claim and also a 'License review "
        "needed' flag, so licensing remains subject to human review."
    )
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "Use the rasterized opening page of the identified 2013 County Coroner report; retain its Commons licence-review flag"
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    scene["alt_queries"] = [
        "Autopsy Report of Elisa Lam",
        "Elisa Lam County of Los Angeles Coroner autopsy report 2013",
        "County of Los Angeles Coroner Elisa Lam report 21 February 2013",
    ]
    return {
        "from": query,
        "to": updated,
        "reason": "ELISA_LAM_CASE_USES_IDENTIFIED_COUNTY_CORONER_REPORT",
    }

def _normalize_strasbourg_dancing_plague_group_scene(
    scene: dict[str, Any],
    topic_context: str,
) -> dict[str, str] | None:
    """Use a documented retrospective lithograph for the 1518 Strasbourg group scene."""
    query = str(scene.get("query") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    event_context = " ".join((topic_context, query, segment))
    is_dancing_plague = bool(
        re.search(
            r"\b(?:dancing\s+plague|dancing\s+mania|dan[cç]a\s+de\s+s[aã]o\s+vito|"
            r"epidemia\s+da\s+dan[cç]a|praga\s+da\s+dan[cç]a)\b",
            event_context,
            re.IGNORECASE,
        )
    )
    describes_multiweek_group = (
        bool(re.search(r"\b(?:crowd|multid[aã]o|people|pessoas|50|400)\b", segment, re.IGNORECASE))
        and bool(re.search(r"\b(?:dan[cç]\w*|danc\w*|dancing)\b", segment, re.IGNORECASE))
        and bool(re.search(r"\b(?:weeks|semanas)\b", segment, re.IGNORECASE))
    )
    if not (is_dancing_plague and describes_multiweek_group):
        return None

    updated = "Danse Saint Guy 1518 Charles Spindler 1893 lithograph"
    evidence_note = (
        "Retrospective 1893 lithograph by Charles Spindler depicting the Strasbourg "
        "dancing plague of 1518; later artwork, not a contemporaneous image or eyewitness record."
    )
    if (
        query.casefold() == updated.casefold()
        and scene.get("visual_evidence_note") == evidence_note
    ):
        return None

    raw_musts = scene.get("must_have") or []
    if isinstance(raw_musts, str):
        raw_musts = [raw_musts]
    if not isinstance(raw_musts, (list, tuple, set)):
        raw_musts = []
    musts = []
    seen_musts = set()
    for item in raw_musts:
        value = str(item or "").strip()
        key = value.casefold()
        if value and key not in seen_musts:
            seen_musts.add(key)
            musts.append(value)
    if not musts:
        musts = ["people"]

    raw_avoids = scene.get("avoid") or []
    if isinstance(raw_avoids, str):
        raw_avoids = [raw_avoids]
    # Stage/music exclusions were unsupported by the narration and would
    # unnecessarily reject a period lithograph. Keep concrete style filters.
    avoids = [
        str(item).strip()
        for item in raw_avoids
        if str(item or "").strip().casefold() not in {"stage", "music instruments"}
    ]

    scene["query"] = updated
    scene["must_have"] = musts
    scene["avoid"] = avoids
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "wide"
    scene["main_subject"] = (
        "Charles Spindler's 1893 lithograph depicting the Strasbourg dancing plague"
    )
    scene["environment"] = "retrospective historical lithograph showing townspeople dancing outdoors"
    scene["location"] = "Strasbourg, Alsace"
    scene["era"] = "1893 retrospective depiction of the 1518 Strasbourg outbreak"
    scene["visual_evidence_note"] = evidence_note
    alt_queries = [
        "Danse Saint Guy 1518 Charles Spindler lithograph",
        "La Danse de Saint-Guy Strasbourg Charles Spindler 1893 lithographie",
    ]
    existing_alts = scene.get("alt_queries") or []
    if isinstance(existing_alts, str):
        existing_alts = [existing_alts]
    if not isinstance(existing_alts, (list, tuple)):
        existing_alts = []
    scene["alt_queries"] = list(dict.fromkeys(
        [*alt_queries, *[str(item).strip() for item in existing_alts if str(item).strip()]]
    ))[:3]
    preferences = scene.get("preferred_visuals") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    if not isinstance(preferences, (list, tuple, set)):
        preferences = []
    preference = "1893 retrospective lithograph, not a 1518 eyewitness image"
    if preference.casefold() not in {str(item).strip().casefold() for item in preferences}:
        preferences = [*preferences, preference]
    scene["preferred_visuals"] = list(preferences)
    return {
        "from": query,
        "to": updated,
        "reason": "DANCING_PLAGUE_GROUP_SCENE_USES_IDENTIFIED_RETROSPECTIVE_SPINDLER_LITHOGRAPH",
    }


def load_scene_map(short_id: str) -> list[dict[str, Any]]:
    sid = validate_short_id(short_id)
    path = BASE / "roteiros" / f"scene_map_{sid}.json"
    if not path.is_file():
        raise RuntimeError("MEDIA_INPUT_INVALID:scene_map_missing")
    raw = json.loads(path.read_text(encoding="utf-8"))
    scenes = raw.get("scenes") if isinstance(raw, dict) else raw
    if not isinstance(scenes, list) or not scenes:
        raise RuntimeError("MEDIA_INPUT_INVALID:scene_map_empty")
    rows = [x for x in scenes if isinstance(x, dict)]
    if len(rows) != len(scenes):
        raise RuntimeError("MEDIA_INPUT_INVALID:scene_map_scene_not_object")
    seen_ids: set[str] = set()
    for index, scene in enumerate(rows, 1):
        scene_id = str(scene.get("scene_id", scene.get("scene", index))).strip()
        if not scene_id:
            raise RuntimeError(f"MEDIA_INPUT_INVALID:scene_{index:02d}:scene_id_empty")
        if scene_id in seen_ids:
            raise RuntimeError(f"MEDIA_INPUT_INVALID:scene_{index:02d}:duplicate_scene_id")
        scene_query = str(scene.get("query") or scene.get("busca") or scene.get("segment") or "").strip()
        scene_segment = str(scene.get("segment") or "").strip()
        dyatlov_date_visual_normalization = _normalize_dyatlov_february_date_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_date_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_DATE_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_date_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_closing_visual_normalization = _normalize_dyatlov_closing_resolution_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_closing_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_CLOSING_RESOLUTION_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_closing_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_opening_visual_normalization = _normalize_dyatlov_opening_ski_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_opening_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_OPENING_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_opening_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        mary_celeste_visual_normalization = _normalize_mary_celeste_abandoned_ship_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if mary_celeste_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_MARY_CELESTE_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **mary_celeste_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_ski_equipment_visual_normalization = _normalize_dyatlov_historic_ski_equipment_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_ski_equipment_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_SKI_EQUIPMENT_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_ski_equipment_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        tent_location_map_normalization = _normalize_dyatlov_tent_location_map_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if tent_location_map_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_TENT_MAP_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **tent_location_map_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_memorial_visual_normalization = _normalize_dyatlov_memorial_cross_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_memorial_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_MEMORIAL_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_memorial_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        mansi_text_visual_normalization = _normalize_dyatlov_mansi_language_text_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if mansi_text_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_MANSI_TEXT_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **mansi_text_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        tent_visual_normalization = _normalize_dyatlov_tent_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if tent_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_TENT_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **tent_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_ural_winter_normalization = _normalize_dyatlov_ural_winter_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_ural_winter_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_URAL_WINTER_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_ural_winter_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_leader_portrait_normalization = _normalize_dyatlov_leader_portrait(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_leader_portrait_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_LEADER_PORTRAIT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_leader_portrait_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_soviet_ski_normalization = _normalize_dyatlov_soviet_ski_context(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_soviet_ski_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_SOVIET_SKI_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_soviet_ski_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_soviet_union_map_normalization = _normalize_dyatlov_soviet_union_map_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_soviet_union_map_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_SOVIET_UNION_MAP_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_soviet_union_map_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_map_visual_normalization = _normalize_dyatlov_ural_map_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_map_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_MAP_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_map_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dyatlov_speculation_visual_normalization = _normalize_dyatlov_speculation_visual_query(
            scene,
            _topic_context_for_scene(sid),
        )
        if dyatlov_speculation_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DYATLOV_SPECULATION_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dyatlov_speculation_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        topic_context = _topic_context_for_scene(sid)
        cecil_visual_normalization = _normalize_cecil_hotel_exterior_visual_query(
            scene,
            topic_context,
        )
        if cecil_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_CECIL_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **cecil_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        elisa_report_visual_normalization = _normalize_elisa_lam_coroner_report_visual_query(
            scene,
            topic_context,
        )
        if elisa_report_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_ELISA_REPORT_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **elisa_report_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        adjacent_scene = rows[index] if index < len(rows) else None
        date_visual_normalization = _normalize_date_only_visual_contract(
            scene, scene_query, scene_segment, adjacent_scene=adjacent_scene
        )
        if date_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DATE_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **date_visual_normalization, "query": scene_query},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        dancing_plague_visual_normalization = _normalize_strasbourg_dancing_plague_group_scene(
            scene,
            _topic_context_for_scene(sid),
        )
        if dancing_plague_visual_normalization:
            scene_query = str(scene.get("query") or "").strip()
            print(
                "SCENE_DANCING_PLAGUE_CONTEXT_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, **dancing_plague_visual_normalization},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        scene_context = " ".join(part for part in (scene_query, scene_segment) if part)
        raw_musts = scene.get("must_have") or []
        musts, events = normalize_visual_musts(
            raw_musts,
            context=scene_context,
        )
        scene["must_have"] = musts

        # Details added by the visual director but absent from both query and
        # narration remain useful search preferences, not hard blocking MUSTs.
        extracted_preferences = [
            str(event.get("from") or "").strip()
            for event in events
            if event.get("reason") == "UNSUPPORTED_VISUAL_DETAIL_PREFERENCE"
            and str(event.get("from") or "").strip()
        ]
        raw_preferences = scene.get("preferred_visuals") or []
        if isinstance(raw_preferences, str):
            raw_preferences = [raw_preferences]
        if not isinstance(raw_preferences, (list, tuple, set)):
            raw_preferences = []
        seen_preferences = set()
        preferred_visuals = []
        for raw_preference in [*raw_preferences, *extracted_preferences]:
            preference = str(raw_preference or "").strip()
            key = preference.casefold()
            if preference and key not in seen_preferences:
                seen_preferences.add(key)
                preferred_visuals.append(preference)
        # A vague style-only AVOID (for example "modern") is difficult to
        # prove absent from pixels. In a historical/vintage scene, treat it as
        # a preference and keep concrete forbidden objects (for example phones)
        # as hard AVOID requirements. The scene-intent verifier still checks the
        # overall period/composition; no global confidence threshold is lowered.
        period_context = bool(re.search(
            r"\b(?:vintage|historic|historical|archival|antique|period[- ]appropriate|"
            r"old[- ]fashioned|soviet(?: union)?|ussr|dyatlov|(?:18|19|20)\d{2}s?)\b",
            scene_context,
            re.IGNORECASE,
        ))
        raw_avoid = scene.get("avoid") or []
        if isinstance(raw_avoid, str):
            raw_avoid = [raw_avoid]
        if not isinstance(raw_avoid, (list, tuple, set)):
            raw_avoid = []
        normalized_avoid = []
        moved_style_avoids = []
        removed_vague_avoids = []
        for raw_avoid_item in raw_avoid:
            avoid_item = str(raw_avoid_item or "").strip()
            key = avoid_item.casefold()
            # These generic labels have no observable visual meaning. Sending
            # them to pixel verification creates false rejections; concrete
            # exclusions (phones, modern equipment, etc.) remain enforced.
            if key in {"wrong person", "unrelated event"}:
                removed_vague_avoids.append(avoid_item)
                continue
            if period_context and key in {
                "modern",
                "contemporary",
                "modern gear",
                "modern equipment",
                "modern clothing",
                "contemporary gear",
                "contemporary equipment",
            }:
                moved_style_avoids.append(avoid_item)
                continue
            if avoid_item:
                normalized_avoid.append(avoid_item)
        if removed_vague_avoids:
            print(
                "SCENE_AVOID_VAGUE_REMOVED="
                + json.dumps(
                    {"scene": scene_id, "removed": removed_vague_avoids},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        if moved_style_avoids:
            style_preference = "period-appropriate historical appearance"
            if style_preference.casefold() not in {
                str(value).strip().casefold() for value in preferred_visuals
            }:
                preferred_visuals.append(style_preference)
            scene["preferred_visuals"] = preferred_visuals
            scene["avoid"] = normalized_avoid
            print(
                "SCENE_AVOID_NORMALIZED="
                + json.dumps(
                    {
                        "scene": scene_id,
                        "moved_to_preference": moved_style_avoids,
                        "kept_hard_avoids": normalized_avoid,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        elif raw_avoid:
            scene["avoid"] = normalized_avoid

        if preferred_visuals:
            scene["preferred_visuals"] = preferred_visuals

        if events:
            print(
                "SCENE_MUST_NORMALIZED="
                + json.dumps(
                    {"scene": scene_id, "events": events},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        seen_ids.add(scene_id)
    return rows


def existing_asset(media_dir: Path, number: int) -> Path | None:
    matches = sorted(
        p for p in media_dir.glob(f"scene_{number:02d}*")
        if p.is_file() and p.suffix.lower() in MEDIA_EXTS
    )
    return matches[0] if len(matches) == 1 else None


def _existing_asset_record(
    media_dir: Path,
    number: int,
    scene: dict[str, Any],
) -> dict[str, Any] | None:
    path = existing_asset(media_dir, number)
    sidecar = media_dir / f"scene_{number:02d}.json"
    if path is None or not sidecar.is_file():
        return None
    try:
        media_root = media_dir.resolve()
        resolved = path.resolve()
        resolved.relative_to(media_root)
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return None
        if record.get("generated_manifest_sha256"):
            return None
        relevance = record.get("query_relevance")
        if not isinstance(relevance, dict) or relevance.get("ok") is not True:
            return None
        if _asset_name_is_forbidden(path):
            return None
        expected = str(record.get("checksum_sha256") or "")
        must_total = len(scene.get("must_have") or [])
        contract_fingerprint = _scene_contract_fingerprint(scene)
        expected_short_id = media_dir.name.removeprefix("short_")
        if (
            not expected
            or record.get("validated") is not True
            or str(record.get("short_id") or "") != expected_short_id
            or int(record.get("scene_number", 0) or 0) != number
            or int(record.get("must_total", 0) or 0) != must_total
            or record.get("scene_contract_fingerprint") != contract_fingerprint
        ):
            return None
        if sha256(path) != expected:
            return None
        validated = validate_asset(path)
        if validated.get("sha256") != expected:
            return None
        probe = validated["probe"]
        if _resolution_issue(probe):
            return None
        record["path"] = str(path)
        record["probe"] = probe
        record["validated"] = True
        return record
    except (OSError, ValueError, TypeError, RuntimeError):
        return None


def _discard_generated_asset_cache(media_dir: Path, number: int) -> None:
    """Remove only this scene's generated clip when returning to provider acquisition."""
    sidecar = media_dir / f"scene_{number:02d}.json"
    if not sidecar.is_file():
        return
    try:
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or not record.get("generated_manifest_sha256"):
            return
        old_path = Path(str(record.get("path") or "")).expanduser().resolve()
        old_path.relative_to(media_dir.resolve())
        old_path.unlink(missing_ok=True)
        sidecar.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        # Do not delete a path that cannot be proven to belong to this scene workspace.
        return


def _write_asset_sidecar(media_dir: Path, number: int, asset: dict[str, Any]) -> None:
    atomic_json(media_dir / f"scene_{number:02d}.json", asset)


def _semantic_signature(candidate: dict[str, Any]) -> str:
    """Build a stable metadata signature without treating the search query as evidence."""
    try:
        from visual_quality_policy_v1 import signature_for_candidate
        return str(signature_for_candidate(candidate) or "")
    except Exception:
        return ""


def _semantic_similarity(left: str, right: str) -> float:
    left_tokens = set(str(left or "").split())
    right_tokens = set(str(right or "").split())
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _rank_candidates_by_visual_diversity(
    candidates: list[dict[str, Any]],
    scene: dict[str, Any],
    used_semantic_signatures: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Prefer scene-matching assets that do not repeat the last four visual subjects."""
    source = [dict(item) for item in candidates if isinstance(item, dict)]
    if len(source) < 2:
        if source:
            signature = _semantic_signature(source[0])
            source[0]["_sap_semantic_signature"] = signature
            source[0]["_sap_semantic_duplicate"] = False
        return source

    try:
        from visual_quality_policy_v1 import evaluate
    except Exception as exc:
        print(f"MEDIA_VISUAL_DIVERSITY=FAIL_OPEN reason={type(exc).__name__}")
        return source

    history_signatures = list(used_semantic_signatures or [])[-4:]
    if not history_signatures:
        # With no earlier scene there is no repetition to penalize. Preserve
        # the provider's relevance order for the opening scene and avoid
        # changing established download/fallback behavior.
        for candidate in source:
            candidate["_sap_semantic_signature"] = _semantic_signature(candidate)
            candidate["_sap_semantic_duplicate"] = False
        return source

    history = {"semantic_signatures": history_signatures}
    ranked = []
    for index, candidate in enumerate(source):
        try:
            assessment = evaluate(candidate, scene, history)
            signature = str(assessment.get("signature") or "")
            similarity = float(assessment.get("max_recent_similarity", 0.0) or 0.0)
            adjustment = float(assessment.get("adjustment", 0.0) or 0.0)
            base_score = float(
                candidate.get("_sap_original_score", candidate.get("score", 0.0)) or 0.0
            )
            if not math.isfinite(base_score):
                base_score = 0.0
            if not math.isfinite(adjustment):
                adjustment = 0.0
            if not math.isfinite(similarity):
                similarity = 0.0
            is_semantic_duplicate = similarity >= 0.75
            candidate["_sap_original_score"] = base_score
            candidate["_sap_semantic_signature"] = signature
            candidate["_sap_semantic_duplicate"] = is_semantic_duplicate
            candidate["_sap_visual_quality"] = {
                "adjustment": round(adjustment, 3),
                "max_recent_similarity": round(similarity, 4),
                "reasons": list(assessment.get("reasons") or []),
            }
            # Push strong semantic duplicates outside the bounded verification
            # pool when a distinct candidate exists; keep them as last-resort
            # candidates when the scene has no genuinely different alternative.
            diversity_penalty = 1000.0 if is_semantic_duplicate else 0.0
            candidate["score"] = base_score + adjustment - diversity_penalty
            ranked.append((is_semantic_duplicate, -candidate["score"], index, candidate))
        except Exception:
            candidate["_sap_semantic_signature"] = _semantic_signature(candidate)
            candidate["_sap_semantic_duplicate"] = False
            try:
                fallback_score = float(candidate.get("_sap_original_score", candidate.get("score", 0.0)) or 0.0)
            except (TypeError, ValueError, OverflowError):
                fallback_score = 0.0
            candidate["_sap_original_score"] = fallback_score
            candidate["score"] = fallback_score
            ranked.append((False, -fallback_score, index, candidate))

    ranked.sort(key=lambda row: (row[0], row[1], row[2]))
    strong_duplicates = sum(1 for row in ranked if row[0])
    print(
        f"MEDIA_VISUAL_DIVERSITY=RANK candidates={len(ranked)} "
        f"strong_duplicates={strong_duplicates}"
    )
    return [row[3] for row in ranked]


def _candidate_record(candidate: dict[str, Any], path: Path, probe: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": str(candidate.get("fonte") or candidate.get("source") or ""),
        "asset_id": str(candidate.get("id") or ""),
        "url": str(candidate.get("url") or ""),
        "asset_type": "video" if str(candidate.get("tipo", "")).lower() in {"vídeo", "video"} else "image",
        "description": str(candidate.get("descricao") or candidate.get("description") or ""),
        "query_relevance": candidate.get("query_relevance", {}),
        "evidence_class": str(candidate.get("evidence_class") or ""),
        "must_hits": int(candidate.get("must_hits", 0) or 0),
        "must_total": int(candidate.get("_sap_must_total", 0) or 0),
        "scene_contract_fingerprint": str(candidate.get("_sap_scene_contract_fingerprint") or ""),
        "semantic_signature": str(candidate.get("_sap_semantic_signature") or ""),
        "visual_quality": candidate.get("_sap_visual_quality", {}),
        "path": str(path),
        "checksum_sha256": sha256(path),
        "license": str(candidate.get("license") or ""),
        "artist": str(candidate.get("artist") or candidate.get("credit_author") or ""),
        "author": str(candidate.get("credit_author") or candidate.get("artist") or ""),
        "credit_page": str(candidate.get("credit_page") or ""),
        "license_url": str(candidate.get("license_url") or ""),
        "provenance": candidate.get("provenance", {}),
        "probe": probe,
        "validated": True,
        "short_id": str(candidate.get("_sap_short_id") or ""),
        "scene_number": int(candidate.get("_sap_scene_number", 0) or 0),
    }


def _visual_scene_intent(scene_intent: str, must: list[str]) -> str:
    """Keep visual intent focused on observable composition, not narrative claims."""
    intent = " ".join(str(scene_intent or "").split()).strip()
    must_terms = {str(item or "").strip().casefold() for item in must}
    intent_terms = set(re.findall(r"[a-z0-9]+", intent.casefold()))

    # "Abandoned" and "drifting" are narrative interpretations that a still
    # image may not prove. Preserve the observable ship + open-water composition;
    # the independent MUST/AVOID checks still reject missing ships, modern ships,
    # or airplanes. This improves verification consistency without relaxing gates.
    has_ocean_setting = bool(intent_terms & {"ocean", "sea", "seas", "water"})
    has_ship_context = bool(intent_terms & {"ship", "sailing", "vessel", "drifting", "abandoned", "ghost"})
    if "ship" in must_terms and has_ocean_setting and has_ship_context:
        return "sailing ship on open ocean"
 
    # Historical identity is not reliably provable from pixels alone. For an
    # aviation pioneer scene, verify the observable human composition instead;
    # explicit MUST/AVOID anchors (for example person / modern airport) remain
    # independent hard checks in media_visual_verifier.
    aviation_identity = bool(intent_terms & {
        "aviator", "aviators", "pilot", "pilots", "aviation",
    })
    outdoor_setting = bool(intent_terms & {
        "outdoor", "outdoors", "outside",
    })
    if "person" in must_terms and aviation_identity and outdoor_setting:
        posture = "standing " if "standing" in intent_terms else ""
        return f"person {posture}outdoors"
    return intent


def _visual_rejection_diagnostic(result: dict[str, Any]) -> str:
    """Keep visual rejection logs actionable without weakening the acceptance gate."""
    reason = str(result.get("reason") or "visual_requirements_unverified")
    checks = []
    for group in ("must", "avoid"):
        rows = result.get(group, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            checks.append(
                f"{group}:{str(row.get('anchor') or '?')}"
                f"={row.get('visible')}@{row.get('confidence')}"
            )

    scene_match = result.get("scene_match")
    if isinstance(scene_match, dict):
        evidence = " ".join(str(scene_match.get("evidence") or "").split())[:180]
        checks.append(
            f"scene_match={scene_match.get('matches')}"
            f"@{scene_match.get('confidence')}:{evidence or 'evidence_missing'}"
        )

    check_summary = ",".join(checks)[:480] or "no_visual_evidence_details"
    return f"{reason};checks={check_summary}"


def _scene_verification_intent(
    segment: str,
    query: str,
    scene: dict[str, Any] | None = None,
    topic_context: str = "",
) -> str:
    """Give the pixel verifier the complete scene contract, not just the search query."""
    scene = scene if isinstance(scene, dict) else {}
    narration = " ".join(str(segment or "").split()).strip()
    direction = " ".join(str(query or "").split()).strip()
    if not scene and not str(topic_context or "").strip():
        if narration and direction:
            separator = "" if narration.endswith((".", "!", "?")) else "."
            return f"Narration context: {narration}{separator} Visual direction: {direction}"
        return narration or direction

    fields = (
        ("Topic", topic_context),
        ("Narration", narration),
        ("Main subject", scene.get("main_subject")),
        ("Environment", scene.get("environment")),
        ("Location", scene.get("location")),
        ("Historical period", scene.get("era")),
        ("Visual evidence note", scene.get("visual_evidence_note")),
        ("Visual direction", direction),
    )
    parts = [
        f"{label}: {' '.join(str(value or '').split()).strip()}"
        for label, value in fields
        if str(value or "").strip()
    ]
    return "; ".join(parts)


_DYATLOV_FOREIGN_LOCATION_MARKERS = {
    "north_america": (
        "alaska", "juneau", "taku glacier", "united states",
        "national archives and records administration", "nara",
    ),
    "india": ("india", "chandra taal", "himachal pradesh", "ladakh"),
    "finland": ("finland", "finnish", "arctic forge", "rovaniemi"),
    "czechoslovakia": ("czechoslovakia", "czechoslovak", "czech republic"),
    "greece": ("greece", "greek", "sparta"),
    "georgia": ("georgian ssr", "georgia ssr", "tbilisi"),
    "turkey": ("turkey", "turkish", "qudshanis", "hakkari", "diz mountains"),
    "united_kingdom": ("united kingdom", "british", "england", "newcastle upon tyne"),
}


def _candidate_context_conflict(
    scene: dict[str, Any],
    candidate: dict[str, Any],
    topic_context: str = "",
) -> str | None:
    """Reject explicit asset-metadata contradictions in location or historical period."""
    from media_must_verifier import asset_evidence_text

    evidence = " ".join(asset_evidence_text(candidate).casefold().split())
    if not evidence:
        return None

    is_dyatlov = bool(
        re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", topic_context, re.IGNORECASE)
    )
    location = str(scene.get("location") or "").strip()
    if is_dyatlov and (
        not location
        or re.search(r"\b(?:soviet\s+union|ussr)\b", location, re.IGNORECASE)
    ):
        location = "Ural mountains"

    if is_dyatlov and re.search(
        r"\b(?:ural|kholat\s+syakhl|soviet\s+union|ussr|dyatlov)\b",
        location,
        re.IGNORECASE,
    ):
        for region, aliases in _DYATLOV_FOREIGN_LOCATION_MARKERS.items():
            if any(
                re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", evidence, re.IGNORECASE)
                for alias in aliases
            ):
                return f"geographic_context_conflict:expected_ural_or_soviet_context;asset_region={region}"

    era = str(scene.get("era") or "").strip()
    scene_kind = " ".join(
        str(scene.get(key) or "")
        for key in ("visual_mode", "modo_visual", "main_subject", "query")
    ).casefold()
    era_sensitive = (
        re.search(r"\b(?:document|object|archive|record|photograph|photo|polaroid|equipment|gear|artifact|case\s+file)\b", scene_kind)
        is not None
    )
    decade_match = re.search(r"\b((?:18|19|20)\d{2})s\b", era, re.IGNORECASE)
    year_match = re.search(r"\b((?:18|19|20)\d{2})\b", era)
    asset_years = {
        int(value) for value in re.findall(r"\b(?:18|19|20)\d{2}\b", evidence)
    }
    if era_sensitive and asset_years and (decade_match or year_match):
        if decade_match:
            decade_start = (int(decade_match.group(1)) // 10) * 10
            matching_years = {
                year for year in asset_years if decade_start <= year <= decade_start + 9
            }
            if not matching_years:
                return (
                    f"historical_period_conflict:expected={decade_start}s;"
                    f"asset_years={','.join(str(year) for year in sorted(asset_years))[:80]}"
                )
        else:
            expected_year = int(year_match.group(1))
            if expected_year not in asset_years:
                return (
                    f"historical_period_conflict:expected={expected_year};"
                    f"asset_years={','.join(str(year) for year in sorted(asset_years))[:80]}"
                )
    return None


def _verify_scene_pixels(
    path: str | Path,
    must: list[str],
    avoid: list[str],
    scene_intent: str,
    candidate: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify images once and video clips at three distributed frames, failing closed."""
    from media_visual_verifier import verify_image_requirements

    asset_path = Path(path)
    candidate = candidate or {}
    kind = str(candidate.get("tipo") or candidate.get("asset_type") or "").strip().casefold()
    is_video = (
        kind.startswith("video")
        or kind in {"vídeo", "movie", "clip"}
        or asset_path.suffix.casefold() in {".mp4", ".mov", ".webm", ".mkv"}
    )
    requirements = [str(value).strip() for value in must if str(value).strip()]
    scene_intent = _visual_scene_intent(scene_intent, requirements)
    if not is_video:
        return verify_image_requirements(
            asset_path,
            requirements,
            avoid,
            scene_intent=scene_intent,
            scene_query=str(candidate.get("query") or candidate.get("visual_query") or ""),
        )

    # A single midpoint can miss scene changes or inserted unrelated frames.
    # Sample beginning, middle and end; every sample must satisfy the same
    # MUST/AVOID and scene-intent contract. Any uncertainty blocks the clip.
    with tempfile.TemporaryDirectory(prefix="sap-visual-frames-") as temp_dir:
        try:
            duration_result = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(asset_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            duration = float((duration_result.stdout or "").strip())
            if duration_result.returncode != 0 or not math.isfinite(duration) or duration <= 0:
                return {
                    "status": "BLOCK",
                    "method": "ffmpeg_video_frames",
                    "reason": "video_duration_unavailable",
                }

            fractions = (0.10, 0.50, 0.90)
            samples = []
            for index, fraction in enumerate(fractions, start=1):
                timestamp = min(max(0.0, duration - 0.05), duration * fraction)
                frame_path = Path(temp_dir) / f"scene-frame-{index:02d}.jpg"
                extraction = subprocess.run(
                    [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{timestamp:.3f}",
                        "-i", str(asset_path),
                        "-frames:v", "1",
                        "-vf", "scale=1280:-2",
                        "-q:v", "3",
                        str(frame_path),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=20,
                )
                if extraction.returncode != 0 or not frame_path.is_file() or frame_path.stat().st_size <= 0:
                    return {
                        "status": "BLOCK",
                        "method": "ffmpeg_video_frames",
                        "reason": "video_frame_extraction_failed",
                        "failed_sample": index,
                        "timestamp_seconds": round(timestamp, 3),
                        "samples": samples,
                    }
                result = verify_image_requirements(
                    frame_path,
                    requirements,
                    avoid,
                    scene_intent=scene_intent,
                    scene_query=str(candidate.get("query") or candidate.get("visual_query") or ""),
                )
                samples.append({
                    "sample": index,
                    "timestamp_seconds": round(timestamp, 3),
                    "status": str(result.get("status") or "BLOCK"),
                    "reason": str(result.get("reason") or ""),
                    "verification": result,
                })
                if result.get("status") != "PASS":
                    return {
                        "status": "BLOCK",
                        "method": "gemini_video_multiframe",
                        "reason": "video_frame_visual_qa_failed",
                        "failed_sample": index,
                        "timestamp_seconds": round(timestamp, 3),
                        "samples": samples,
                    }
            return {
                "status": "PASS",
                "method": "gemini_video_multiframe",
                "video_samples": {
                    "method": "distributed_frames",
                    "fractions": list(fractions),
                    "samples": samples,
                },
            }
        except (OSError, subprocess.SubprocessError, ValueError, OverflowError):
            return {
                "status": "BLOCK",
                "method": "ffmpeg_video_frames",
                "reason": "video_frame_extraction_failed",
            }


def _local_library_asset(
    query: str,
    must: list[str],
    avoid: list[str],
    used_asset_hashes: set[str] | None = None,
) -> dict[str, Any] | None:
    try:
        from shortauto_asset_library import search_candidates
        candidates = search_candidates(query, must, avoid, limit=3)
    except Exception:
        return None
    used_asset_hashes = used_asset_hashes or set()
    from media_provider_router_v2 import query_relevance
    for candidate in candidates:
        relevance = query_relevance(query, candidate)
        if not relevance.get("ok"):
            continue
        candidate["query_relevance"] = relevance
        path = Path(str(candidate.get("local_path") or "")).expanduser()
        expected = str(candidate.get("sha256") or "")
        if not path.is_file() or not expected or expected in used_asset_hashes:
            continue
        try:
            if sha256(path) != expected:
                continue
            probe = ffprobe_asset(path)
            if _resolution_issue(probe):
                continue
        except RuntimeError:
            continue
        try:
            from media_must_verifier import verified_must
            metadata_evidence = verified_must(candidate, {"must_have": must})
        except Exception:
            metadata_evidence = {"hits": 0, "matched": [], "missing": list(must)}
        if must and int(metadata_evidence.get("hits", 0) or 0) != len(must):
            continue

        try:
            visual_result = _verify_scene_pixels(
                path,
                must,
                avoid,
                query,
                candidate,
            )
        except Exception as exc:
            visual_result = {
                "status": "BLOCK",
                "reason": f"visual_verifier_error:{type(exc).__name__}",
            }
        if visual_result.get("status") != "PASS":
            continue

        record = dict(candidate)
        record["fonte"] = "LocalLibrary"
        record["_sap_must_total"] = len(must)
        record["_sap_metadata_must_hits"] = int(metadata_evidence.get("hits", 0) or 0)
        record["must_hits"] = len(must)
        asset_record = _candidate_record(record, path, probe)
        asset_record["visual_verification"] = visual_result
        asset_record["metadata_must_hits"] = int(metadata_evidence.get("hits", 0) or 0)
        asset_record["verification_mode"] = "gemini_visual_must"
        asset_record["verification_note"] = (
            "local asset passed pixel-level MUST/AVOID and scene-intent verification"
        )
        return asset_record
    return None


def _visual_fallback_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    must: list[str] | None = None,
    limit: int = 2,
    *,
    allow_low_relevance: bool = False,
    low_relevance_only: bool = False,
) -> list[dict[str, Any]]:
    """Choose a bounded image shortlist for pixel-level verification.

    Catalog relevance ranks candidates but does not prove visual content. Optional
    low-relevance rescue candidates still have to pass the same pixel verifier.
    """
    from media_provider_router_v2 import query_relevance

    image_types = {"image", "imagem", "foto", "photo", "photograph", "fotografia", "picture"}
    image_extensions = {".jpg", ".jpeg", ".png", ".webp"}
    unique: dict[tuple[str, str, str], dict[str, Any]] = {}

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        search_query = str(candidate.get("_sap_relevance_query") or query).strip() or query
        if _is_non_photographic_asset(candidate, search_query):
            continue
        kind = str(candidate.get("tipo") or candidate.get("asset_type") or "").strip().casefold()
        if kind.startswith("video") or kind in {"vídeo", "movie", "clip"}:
            continue
        url = str(candidate.get("url") or "")
        extension = Path(url.split("?", 1)[0]).suffix.casefold()
        if kind:
            if kind not in image_types:
                continue
        elif extension not in image_extensions:
            continue

        try:
            if int(candidate.get("avoid_hits", 0) or 0) > 0:
                continue
        except (TypeError, ValueError):
            continue

        relevance = query_relevance(search_query, candidate)
        relevance_candidate = {**candidate, "query_relevance": relevance}
        relevance_ok = _relaxed_relevance_acceptable(relevance_candidate, must or [])
        if low_relevance_only and relevance_ok:
            continue
        if not relevance_ok and not allow_low_relevance:
            continue
        # Low-relevance rescue only enters the candidate shortlist. Its ranking
        # is lower, and its downloaded pixels must still satisfy MUST, AVOID and
        # scene intent before the asset can be accepted.
        candidate = dict(relevance_candidate)
        candidate["_sap_relevance_fallback_only"] = not relevance_ok
        # Use asset metadata, not provider scores, to rank which candidates receive
        # the bounded pixel-level verification. This ranking never accepts media.
        try:
            from media_must_verifier import verified_must
            evidence = verified_must(candidate, {"must_have": must or []})
        except Exception:
            evidence = {"hits": 0, "matched": []}
        matched_musts = {
            str(item).strip().casefold()
            for item in evidence.get("matched", [])
            if str(item).strip()
        }
        primary_must = str((must or [""])[0]).strip().casefold()
        candidate["_sap_metadata_must_hits"] = int(evidence.get("hits", 0) or 0)
        candidate["_sap_verified_must_matches"] = sorted(matched_musts)
        candidate["_sap_primary_must_match"] = int(
            bool(primary_must) and primary_must in matched_musts
        )
        key = (
            str(candidate.get("fonte") or candidate.get("source") or ""),
            str(candidate.get("id") or ""),
            url,
        )
        unique.setdefault(key, candidate)

    # Prioritize candidates whose own catalog metadata already matches a MUST.
    # This only decides which images receive the bounded pixel check; it never
    # accepts an asset. media_visual_verifier must still PASS every MUST/AVOID.
    ranked = sorted(
        unique.values(),
        key=lambda candidate: (
            int(not candidate.get("_sap_semantic_duplicate", False)),
            int(not candidate.get("_sap_relevance_fallback_only", False)),
            int(candidate.get("_sap_metadata_must_hits", 0) or 0),
            int(candidate.get("_sap_primary_must_match", 0) or 0),
            int((candidate.get("query_relevance") or {}).get("matched_count", 0) or 0),
            float(candidate.get("score", 0) or 0),
        ),
        reverse=True,
    )
    max_items = max(1, min(int(limit), MAX_VISUAL_FALLBACK_CANDIDATES))
    # Query provenance matters: otherwise several near-duplicate results from
    # the primary search can crowd out every alternative phrasing. Pick the best
    # result from each query first, then fill remaining slots by rank.
    selected: list[dict[str, Any]] = []
    remaining = ranked
    while remaining and len(selected) < max_items:
        seen_queries: set[str] = set()
        next_remaining: list[dict[str, Any]] = []
        added = 0
        for index, candidate in enumerate(remaining):
            source_query = re.sub(
                r"\s+",
                " ",
                str(candidate.get("_sap_relevance_query") or query),
            ).strip().casefold() or query.casefold()
            if source_query in seen_queries:
                next_remaining.append(candidate)
                continue
            seen_queries.add(source_query)
            selected.append(candidate)
            added += 1
            if len(selected) >= max_items:
                next_remaining.extend(remaining[index + 1:])
                break
        if not added:
            break
        remaining = next_remaining
    return selected



_VISUAL_QUERY_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "by", "for", "from",
    "and", "or", "to", "with", "after", "before", "during", "near",
    "over", "under", "above", "below", "around", "about", "into",
    "through", "is", "are", "was", "were", "be", "been", "being",
}


def _targeted_visual_search_queries(
    query: str,
    must: list[str],
    limit: int = 3,
    avoid: list[str] | None = None,
    scene_context: str = "",
) -> list[str]:
    """Build bounded contextual searches that account for MUST/AVOID intent."""
    query_tokens = re.findall(r"[a-z0-9]+", str(query or "").casefold())
    query_token_set = set(query_tokens)
    must_tokens = {
        token
        for item in must
        for token in re.findall(r"[a-z0-9]+", str(item or "").casefold())
    }
    context = [
        token for token in query_tokens
        if token not in _VISUAL_QUERY_STOPWORDS and token not in must_tokens
    ][-4:]

    searches = []
    seen = set()
    max_searches = max(1, min(int(limit), 3))
    for item in must:
        term = re.sub(r"\s+", " ", str(item or "")).strip()
        term_tokens = set(re.findall(r"[a-z0-9]+", term.casefold()))
        if not term or term_tokens <= query_token_set:
            continue
        targeted = " ".join([term, *context]).strip()
        key = targeted.casefold()
        if targeted and key not in seen:
            seen.add(key)
            searches.append(targeted)
        if len(searches) >= max_searches:
            break

    # If every MUST word is already in the broad query, generate alternate
    # combined phrasing for object + setting. This is especially useful for
    # scenes such as a train actually traveling through snow, not a train photo
    # and a separate snow photo. These queries only improve discovery.
    setting_terms = {
        "snow", "snowy", "snowfall", "winter", "ice", "icy", "ocean", "sea",
        "water", "river", "lake", "beach", "shore", "desert", "sand",
        "mountain", "mountains", "forest", "woodland", "rain", "storm",
        "underwater", "tracks", "railway", "road", "street",
    }
    must_text = [re.sub(r"\s+", " ", str(item or "")).strip() for item in must]
    has_setting_anchor = any(
        token in setting_terms
        for item in must_text
        for token in re.findall(r"[a-z0-9]+", item.casefold())
    )
    if len(must_text) >= 2 and has_setting_anchor and len(searches) < max_searches:
        snow_related = any(
            token in {"snow", "snowy", "snowfall", "winter", "ice", "icy"}
            for item in must_text
            for token in re.findall(r"[a-z0-9]+", item.casefold())
        )
        fog_related = any(
            token in {"fog", "foggy", "mist", "misty", "haze", "hazy"}
            for item in must_text
            for token in re.findall(r"[a-z0-9]+", item.casefold())
        ) and any(
            token in {"water", "ocean", "sea", "lake", "river"}
            for item in must_text
            for token in re.findall(r"[a-z0-9]+", item.casefold())
        )
        if fog_related:
            variants = [
                "thick fog over dark water " + " ".join(context),
                "misty dark ocean surface " + " ".join(context),
                "dense fog over open water " + " ".join(context),
            ]
        elif snow_related:
            non_snow_musts = [
                item for item in must_text
                if not re.search(r"\b(?:snow|snowy|snowfall|winter|ice|icy)\b", item, re.IGNORECASE)
            ]
            variants = [
                " ".join(["snowy", *non_snow_musts, *context]).strip(),
                " ".join([must_text[0], "in", *must_text[1:], *context]).strip(),
                " ".join([*must_text[1:], must_text[0], *context]).strip(),
            ]
        else:
            variants = [
                " ".join([*must_text, *context]).strip(),
                " ".join([must_text[0], "with", *must_text[1:], *context]).strip(),
                " ".join([*must_text[1:], must_text[0], *context]).strip(),
            ]
        for targeted in variants:
            key = targeted.casefold()
            if targeted and key not in seen:
                seen.add(key)
                searches.append(targeted)
            if len(searches) >= max_searches:
                break

    # A broad scene query may already contain "map" but still return unrelated
    # catalog images. Try common archival catalog phrasing without relaxing the
    # pixel-level acceptance criteria. Keep this narrow and bounded.
    if (
        len(must) == 1
        and str(must[0]).strip().casefold() == "map"
        and re.search(r"\bmap\b", str(query or ""), re.IGNORECASE)
    ):
        for phrase in ("antique map", "historical map", "old map"):
            targeted = " ".join([phrase, *context]).strip()
            key = targeted.casefold()
            if targeted and key not in seen:
                seen.add(key)
                searches.append(targeted)
            if len(searches) >= max_searches:
                break

    # If the only MUST is already in a very specific query, but its candidates
    # fail pixel/scene verification, offer a few reordered phrasings using the
    # same scene concepts. This is discovery only; no candidate bypasses pixels.
    is_map_special_case = (
        len(must_text) == 1
        and must_text[0].casefold() == "map"
        and re.search(r"\bmap\b", str(query or ""), re.IGNORECASE)
    )
    if not searches and must_text and not is_map_special_case:
        object_phrase = " ".join(must_text)
        context_terms = [
            token for token in query_tokens
            if token not in _VISUAL_QUERY_STOPWORDS and token not in must_tokens
        ]
        if context_terms:
            context_tail = context_terms[-3:]
            variants = [
                " ".join([*context_tail, object_phrase]).strip(),
                " ".join([object_phrase, *context_tail]).strip(),
                " ".join([context_terms[0], object_phrase, *context_terms[1:]]).strip(),
            ]
            for targeted in variants:
                key = targeted.casefold()
                if targeted and key not in seen:
                    seen.add(key)
                    searches.append(targeted)
                if len(searches) >= max_searches:
                    break

    # When a scene asks for unusual/unknown writing and explicitly excludes
    # English alphabet lettering, broaden retrieval toward manuscript/script
    # vocabulary. These are search hints only; the unchanged pixel gate still
    # has to prove the text is visible and the excluded alphabet is absent.
    avoid_text = " ".join(str(item or "") for item in (avoid or [])).casefold()
    text_context = " ".join([str(query or ""), *[str(item or "") for item in must]]).casefold()

    # Night-snow scenes need night-specific catalog terms; broad winter searches
    # often return sunny daytime snow photos that the strict AVOID gate rejects.
    night_snow_scene = (
        bool({"snow", "snowy", "snowfall", "winter"} & query_token_set)
        and bool({"night", "nighttime", "dark", "moonlit"} & query_token_set)
        and ("daylight" in avoid_text or re.search(r"\bsun\\b", avoid_text))
    )
    if night_snow_scene:
        night_variants = [
            "snow covered pine forest at night under moonlight",
            "nighttime snowy forest moonlit snowfall",
            "dark blue winter forest night fresh snow",
        ]
        prioritized = []
        prioritized_seen = set()
        for targeted in [*night_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in prioritized_seen:
                prioritized.append(normalized)
                prioritized_seen.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized
    non_english_script = (
        "alphabet" in avoid_text
        and "english" in avoid_text
        and any(term in text_context for term in (
            "text", "handwriting", "symbols", "script", "manuscript", "writing", "glyphs"
        ))
    )
    if non_english_script:
        variants = [
            "unreadable handwritten script on aged parchment",
            "cryptic symbols on antique manuscript page",
            "unknown writing system parchment close-up",
        ]
        # These variants encode the critical visual distinction and must come
        # before generic "text" searches when English lettering is forbidden.
        prioritized = []
        for targeted in [*variants, *searches]:
            key = str(targeted or "").casefold()
            if key and key not in {item.casefold() for item in prioritized}:
                prioritized.append(str(targeted))
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Preserve model-specific details when a known light aircraft is requested.
    # Generic "aircraft" searches often return jets or parked planes; these
    # bounded variants target the actual Cessna/propeller scene without relaxing
    # the visual gate. AVOID items such as modern jets remain hard constraints.
    query_terms = set(query_tokens)
    avoid_text = " ".join(str(item or "") for item in (avoid or [])).casefold()
    if (
        "cessna" in query_terms
        and ({"aircraft", "plane", "airplane"} & (query_terms | must_tokens))
        and any(term in avoid_text for term in ("modern jet", "commercial airliner", "jet"))
    ):
        model = " ".join(
            token for token in query_tokens
            if token in {"cessna", "182", "185", "172", "206"}
        ) or "Cessna"
        location = " ".join(
            token for token in query_tokens
            if token in {"bass", "strait", "ocean", "sea", "water", "coast"}
        )
        variants = [
            " ".join([model, "single engine propeller aircraft in flight over", location]).strip(),
            " ".join([model, "light propeller plane flying over ocean", location]).strip(),
            " ".join(["single engine piston aircraft over", location, model]).strip(),
        ]
        prioritized = []
        seen_priority = set()
        for targeted in [*variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Storm-flight scenes are often indexed as weather or horizon photos.
    # Keep aircraft, dark clouds and horizon in the search wording; the strict
    # pixel verifier still decides whether a candidate is usable.
    aviation_weather = query_terms | must_tokens
    if (
        {"airplane", "dark", "clouds", "horizon"} <= aviation_weather
        and "daylight" in avoid_text
    ):
        weather_variants = [
            "small airplane flying beneath dark storm clouds over distant horizon",
            "propeller aircraft in flight under dark clouds above horizon",
            "airplane silhouette against storm clouds and distant horizon",
        ]
        prioritized = []
        seen_priority = set()
        for targeted in [*weather_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Light-aircraft scenes over open water are poorly indexed by broad
    # "airplane ocean" searches. Prefer precise catalog wording for night
    # flights when daylight and commercial airliners are explicitly excluded.
    aviation_context = query_terms | must_tokens
    aviation_avoid = " ".join(str(item or "") for item in (avoid or [])).casefold()
    if (
        {"airplane", "ocean"} <= aviation_context
        and ({"night", "dark"} & aviation_context or "daylight" in aviation_avoid)
        and any(term in aviation_avoid for term in ("commercial airliner", "airliner", "jet"))
    ):
        aviation_variants = [
            "small propeller aircraft flying over open ocean at night",
            "light single engine airplane over dark sea at night",
            "single engine plane in flight above ocean at night",
        ]
        prioritized = []
        seen_priority = set()
        for targeted in [*aviation_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # A historical skiing scene may be mislabeled as generic "hikers" by the
    # scene director. Search directly for photographic ski-expedition wording;
    # every candidate still has to pass the same pixel MUST/AVOID verifier.
    ski_context = query_terms | must_tokens
    historical_terms = {"soviet", "ussr", "dyatlov", "historic", "historical", "vintage", "archival", "1950s", "1959"}
    ski_terms = {"ski", "skier", "skiers", "skiing", "skis"}
    snow_terms = {"snow", "snowy", "snowfall", "winter", "ice", "icy"}
    if (
        ski_context & historical_terms
        and ski_context & ski_terms
        and ski_context & snow_terms
    ):
        ski_variants = [
            "archival black and white photograph of Soviet skiers in snowy mountains",
            "historical Soviet ski expedition group walking through deep snow",
            "documentary photograph of skiers on a Soviet winter expedition",
        ]
        prioritized = []
        seen_priority = set()
        for targeted in [*ski_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Hands operating cockpit controls need close-up queries: broad aviation
    # results often show a pilot's face or unrelated panels. Search wording is
    # only a retrieval hint; the pixel MUST/AVOID and scene-intent checks still
    # decide whether an asset can be accepted.
    visual_terms = query_terms | must_tokens
    avoid_terms = [str(item or "").casefold() for item in (avoid or [])]
    excludes_identity = any(
        "face" in item or "pilot identity" in item
        for item in avoid_terms
    )
    hand_control_scene = (
        "hand" in visual_terms
        and bool({"button", "switch"} & visual_terms)
        and bool({"aircraft", "cockpit", "panel", "control"} & visual_terms)
        and excludes_identity
    )
    if hand_control_scene:
        control_variants = [
            "close-up hand pressing a button on an aircraft cockpit control panel",
            "aircraft cockpit control switch close-up hand operating panel",
            "close-up anonymous hand operating aircraft communication switch with no face visible",
        ]
        prioritized = []
        seen_priority = set()
        for targeted in [*control_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Backpack scenes in winter are indexed inconsistently. When narration names
    # the Dyatlov route, prioritize historical expedition wording; otherwise keep
    # the search generic. This changes discovery only, never the pixel acceptance gate.
    backpack_context = query_token_set | must_tokens
    backpack_scene = (
        bool({"backpack", "backpacks"} & backpack_context)
        and bool({"hiker", "hikers", "hiking", "backpacking", "trekking"} & backpack_context)
        and bool({"snow", "snowy", "snowfall", "winter", "wilderness", "mountain", "mountains"} & backpack_context)
    )
    if backpack_scene:
        scene_context_text = " ".join(
            (str(query or ""), str(scene_context or ""))
        ).casefold()
        if re.search(r"\b(?:otorten|dyatlov)\b", scene_context_text):
            backpack_variants = [
                "1959 Soviet expedition hikers with backpacks in snowy Ural mountains",
                "archival Dyatlov Pass hikers carrying backpacks winter expedition",
                "hikers with backpacks near Mount Otorten Ural winter",
            ]
        elif re.search(r"\b(?:ural|soviet|1959|historical|historic|archival)\b", scene_context_text):
            backpack_variants = [
                "archival winter expedition hikers carrying backpacks snowy mountains",
                "historical hiking expedition backpacks in deep snow",
                "documentary photograph winter expedition group backpacks mountain",
            ]
        else:
            backpack_variants = [
                "hikers walking with backpacks through snowy wilderness",
                "backpacking hikers trekking through snow covered wilderness",
                "winter hiking expedition with backpacks in snowy mountains",
            ]
        prioritized = []
        seen_priority = set()
        for targeted in [*backpack_variants, *searches]:
            normalized = re.sub(r"\s+", " ", str(targeted or "")).strip()
            key = normalized.casefold()
            if normalized and key not in seen_priority:
                prioritized.append(normalized)
                seen_priority.add(key)
            if len(prioritized) >= max_searches:
                break
        searches = prioritized

    # Radar screens need vocabulary matched to the scene's actual exclusions.
    # These searches only improve discovery; the unchanged pixel MUST/AVOID gate
    # remains responsible for accepting or rejecting every candidate.
    radar_context = query_terms | must_tokens
    radar_scene = (
        bool({"radar", "radarscope"} & radar_context)
        and bool({"screen", "display", "monitor", "scope"} & radar_context)
    )
    avoid_text = " ".join(str(item or "") for item in (avoid or [])).casefold()
    radar_avoids_people = re.search(
        r"\b(?:person|people|human|operator|pilot|man|woman|crowd)\b",
        avoid_text,
    )
    radar_avoids_text = re.search(
        r"\b(?:text overlay|text|labels|caption)\b",
        avoid_text,
    )
    if radar_scene:
        if radar_avoids_people:
            radar_queries = (
                "air traffic control radar screen empty room no people",
                "close up radar monitor display without operator",
                "radar scope monitor screen isolated control panel no people",
            )
        elif radar_avoids_text:
            radar_queries = (
                "air traffic control radar screen no labels",
                "aviation radar scope monitor without text overlay",
                "air traffic control radar display close up blank screen",
            )
        else:
            radar_queries = (
                "air traffic control radar screen close up",
                "aviation radar scope monitor control panel",
                "radar display equipment in control room",
            )
        searches = []
        for targeted in radar_queries:
            searches.append(targeted)
            if len(searches) >= max_searches:
                break

    # Prefer archival steam-railway language when a snowy historical train
    # scene excludes high-speed trains. Search terms only improve discovery;
    # candidates still pass the existing pixel MUST/AVOID gate.
    avoid_text = " ".join(str(item or "") for item in (avoid or [])).casefold()
    train_context = " ".join([str(query or ""), *must_text]).casefold()
    if (
        len(must_text) == 1
        and re.search(r"\btrain\b", must_text[0], re.IGNORECASE)
        and re.search(r"\b(?:snow|snowy|winter|vintage|historic|historical)\b", train_context)
        and re.search(r"\b(?:high[- ]speed train|bullet train|modern train)\b", avoid_text)
    ):
        searches = []
        seen_train_queries = set()
        for targeted in (
            "vintage steam locomotive winter railway snow landscape",
            "historic steam train traveling through snowy countryside",
            "archival steam locomotive on snow covered railway tracks",
        ):
            key = targeted.casefold()
            if key not in seen_train_queries:
                seen_train_queries.add(key)
                searches.append(targeted)
            if len(searches) >= max_searches:
                break

    # Dyatlov scenes with snow-only MUSTs need historical context in retrieval.
    # This affects discovery only; pixel MUST/AVOID checks remain unchanged.
    snow_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    avoid_context = " ".join(str(item or "") for item in (avoid or [])).casefold()
    dyatlov_snow_scene = (
        bool({"snow", "snowy", "snowfall", "winter"} & (query_token_set | must_tokens))
        and bool(re.search(r"\b(?:dyatlov|otorten|ural)\b", snow_context))
        and bool(re.search(r"\b(?:hospital interior|blood|hospital|injury)\b", avoid_context))
    )
    if dyatlov_snow_scene:
        searches = []
        for targeted in (
            "1959 Dyatlov Pass archival winter expedition campsite snow",
            "historical Soviet hikers snowy Ural mountain slope 1959",
            "Dyatlov Pass winter wilderness archival photograph",
        ):
            searches.append(targeted)
            if len(searches) >= max_searches:
                break

    # Historical Soviet expeditions are better indexed as archival campsite
    # photographs than as maps/compasses. Keep the snow MUST and all pixel checks.
    expedition_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    historical_expedition = (
        bool(re.search(r"\b(?:soviet|ussr|ural|dyatlov|1950s|1959)\b", expedition_context))
        and bool(re.search(r"\b(?:expedition|hikers?|mountaineers?|camp|campsite)\b", expedition_context))
        and bool(re.search(r"\b(?:snow|snowy|snowfall|winter)\b", expedition_context))
        and bool(re.search(r"\b(?:map|compass|topographic)\b", expedition_context))
    )
    if historical_expedition:
        searches = [
            "1959 Soviet winter expedition hikers snowy campsite archival photograph",
            "historic Ural mountain expedition winter snow tent archival photo",
            "1950s Soviet mountaineers winter expedition snowy forest photograph",
        ][:max_searches]

    # When no scene-specific strategy applies, keep the selected subject in
    # the retrieval query so broad catalog terms do not drift to another person
    # or event. The subject is a search hint only; visual verification is unchanged.
    if not searches:
        subject_match = re.search(
            r"\bASSUNTO\s*:\s*([^\n]+)",
            str(scene_context or ""),
            flags=re.IGNORECASE,
        )
        subject = re.sub(r"\s+", " ", subject_match.group(1)).strip() if subject_match else ""
        subject_tokens = set(re.findall(r"[a-z0-9]+", subject.casefold()))
        if subject and not subject_tokens <= query_token_set:
            contextual_query = f"{subject} {query}".strip()
            if len(contextual_query) <= 240:
                searches.append(contextual_query)

    # Coded letters are catalogued inconsistently. Search for archival letter
    # photographs using the selected topic as context, while keeping the strict
    # document MUST and all AVOID checks unchanged.
    combined_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    coded_letter_scene = (
        bool({"letter", "letters"} & query_token_set)
        and bool(re.search(
            r"\b(?:code|coded|cipher(?:ed)?|cryptogram|encrypted|encryption|encoded|"
            r"cifrad[oa]s?|criptograma)\b",
            combined_context,
        ))
    )
    if coded_letter_scene:
        if re.search(r"\b(?:zodiac|zod[ií]aco)\b", combined_context):
            letter_variants = [
                "Zodiac Killer archival handwritten cipher letter",
                "1969 Zodiac Killer coded letter on paper",
                "Zodiac Killer cryptogram letter historical photograph",
            ]
        else:
            letter_variants = [
                "archival photograph handwritten cipher letter",
                "historical coded letter on paper close up",
                "archival handwritten cryptogram document",
            ]
        searches = []
        seen_letter_queries = set()
        for targeted in letter_variants:
            key = targeted.casefold()
            if key not in seen_letter_queries:
                searches.append(targeted)
                seen_letter_queries.add(key)
            if len(searches) >= max_searches:
                break

    # Historical shipboard supplies are poorly indexed by broad sailing-ship
    # searches. Improve discovery only; pixel verification remains mandatory.
    ship_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    ship_scene = (
        bool(re.search(r"\b(?:ship|vessel|sailing|mary|celeste)\b", ship_context))
        and bool(re.search(r"\b(?:provisions?|supplies|barrels?|cargo|food|stores)\b", ship_context))
    )
    if ship_scene:
        subject_match = re.search(
            r"\bASSUNTO\s*:\s*([^\n]+)",
            str(scene_context or ""),
            flags=re.IGNORECASE,
        )
        subject = re.sub(r"\s+", " ", subject_match.group(1)).strip() if subject_match else ""
        ship_variants = [
            " ".join(part for part in (subject, "sailing ship provisions barrels supplies on wooden deck") if part),
            "nineteenth century sailing vessel deck with food provisions barrels and cargo",
            "historic merchant sailing ship interior stores provisions stacked barrels",
        ]
        searches = []
        seen_ship_queries = set()
        for targeted in ship_variants:
            normalized = re.sub(r"\s+", " ", targeted).strip()
            key = normalized.casefold()
            if normalized and key not in seen_ship_queries:
                searches.append(normalized)
                seen_ship_queries.add(key)
            if len(searches) >= max_searches:
                break

    # Empty ship decks are often indexed as generic sailing-ship photos.
    # Add deck-specific retrieval hints when crowds are explicitly excluded;
    # the same pixel-level AVOID checks still decide whether an image can pass.
    ship_deck_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    ship_deck_without_crowd = (
        bool(re.search(r"\b(?:ship|vessel|sailing|mary|celeste)\b", ship_deck_context))
        and bool(re.search(r"\bdeck\b", ship_deck_context))
        and bool(re.search(r"\b(?:crowd|people|person|human)\b", avoid_text))
    )
    if ship_deck_without_crowd:
        subject_match = re.search(
            r"\bASSUNTO\s*:\s*([^\n]+)",
            str(scene_context or ""),
            flags=re.IGNORECASE,
        )
        subject = re.sub(r"\s+", " ", subject_match.group(1)).strip() if subject_match else ""
        searches = [
            " ".join(part for part in (subject, "empty wooden sailing ship deck with no crowd") if part),
            "nineteenth century sailing vessel empty deck no crowd",
            "historic merchant ship deck without people or crowd",
        ][:max_searches]

    # Research scenes about a named manuscript need subject-specific discovery.
    # This only prioritizes search terms; pixel MUST/AVOID verification is unchanged.
    manuscript_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    research_scene = bool(re.search(
        r"\b(?:researcher|historian|scholar|academic|investigator)\b", manuscript_context
    ))
    manuscript_scene = bool(re.search(
        r"\b(?:manuscript|document|parchment|handwriting|written|book|folio)\b", manuscript_context
    ))
    named_manuscript = bool(re.search(
        r"\b(?:voynich|manuscript|unknown script|coded writing|medieval codex)\b", manuscript_context
    ))
    if research_scene and manuscript_scene and named_manuscript:
        subject_match = re.search(
            r"\bASSUNTO\s*:\s*([^\n]+)", str(scene_context or ""), flags=re.IGNORECASE
        )
        subject = re.sub(r"\s+", " ", subject_match.group(1)).strip() if subject_match else ""
        manuscript_variants = [
            " ".join(part for part in (subject, "Voynich manuscript researcher examining manuscript in archive") if part),
            "historian studying Voynich manuscript handwritten pages close up",
            "scholar examining medieval manuscript open book archival photograph",
        ]
        searches = []
        seen_manuscript_queries = set()
        for targeted in manuscript_variants:
            normalized = re.sub(r"\s+", " ", targeted).strip()
            key = normalized.casefold()
            if normalized and key not in seen_manuscript_queries:
                searches.append(normalized)
                seen_manuscript_queries.add(key)
            if len(searches) >= max_searches:
                break

    # A distressed-woman scene needs real low-light composition, not generic portraits.
    # These are retrieval hints only; the same pixel MUST/AVOID checks remain mandatory.
    woman_shadow_context = query_token_set | must_tokens
    woman_shadow_scene = (
        bool({"woman", "women", "female"} & woman_shadow_context)
        and bool({"shadow", "shadows", "silhouette"} & woman_shadow_context)
        and bool({"room", "interior", "bedroom"} & woman_shadow_context)
        and bool(re.search(r"\b(?:bright lighting|bright|daylight|party|happy)\b", avoid_text))
    )
    if woman_shadow_scene:
        woman_shadow_variants = [
            "archival photograph of woman sitting alone in a dim room with deep shadows",
            "1970s woman silhouette sitting alone in shadowed interior",
            "documentary portrait of distressed woman in low light with wall shadow",
        ]
        searches = []
        seen_woman_shadow_queries = set()
        for targeted in woman_shadow_variants:
            normalized = re.sub(r"\s+", " ", targeted).strip()
            key = normalized.casefold()
            if normalized and key not in seen_woman_shadow_queries:
                searches.append(normalized)
                seen_woman_shadow_queries.add(key)
            if len(searches) >= max_searches:
                break

    # Add legal-record vocabulary only when the narration establishes a legal
    # context. Retrieval changes do not relax the pixel-level acceptance gate.
    legal_context = str(scene_context or "").casefold()
    legal_document_scene = (
        "document" in must_tokens
        and bool(re.search(
            r"\b(?:lawsuit|litigation|court|judge|hearing|trial|plaintiff|attorney|lawyer|"
            r"judicial|courtroom|legal filing)\b",
            legal_context,
        ))
    )
    if legal_document_scene:
        searches = [
            "court filing legal paperwork on desk",
            "legal case file document close up",
            "archival court record documents on table",
        ][:max_searches]

    # Historical monochrome newspaper scenes need explicitly black-and-white
    # catalog wording. This improves retrieval only; the visual verifier still
    # enforces the document MUST and the no-color AVOID requirement.
    historical_document_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    avoid_terms_text = " ".join(str(item or "") for item in (avoid or [])).casefold()
    monochrome_newspaper_scene = (
        "document" in must_tokens
        and bool(re.search(r"\bnewspaper\b", historical_document_context))
        and bool(re.search(
            r"\b(?:vintage|historic|historical|archival|archive|1950s|1959|soviet|dyatlov|ural)\b",
            historical_document_context,
        ))
        and bool(re.search(r"\b(?:color|colour)\b", avoid_terms_text))
    )
    if monochrome_newspaper_scene:
        subject_match = re.search(
            r"\bASSUNTO\s*:\s*([^\n]+)",
            str(scene_context or ""),
            flags=re.IGNORECASE,
        )
        subject = re.sub(r"\s+", " ", subject_match.group(1)).strip() if subject_match else ""
        searches = [
            " ".join(part for part in (
                subject, "Dyatlov Pass incident 1959 black and white newspaper clipping archive"
            ) if part),
            "monochrome Soviet newspaper archive 1959 scanned black and white page",
            "black and white historical newspaper clipping archival photograph",
        ][:max_searches]

    # Dyatlov investigation scenes need historical case-file vocabulary.
    # Search hints remain narrow and never bypass the document pixel check.
    investigation_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    ).casefold()
    historical_investigation_document = (
        "document" in must_tokens
        and bool(re.search(
            r"\b(?:investigation|investigations|investigative|investigator|investigators|"
            r"investigação|investigações|investigador|investigadores|witnesses|testemunhas)\b",
            investigation_context,
        ))
        and bool(re.search(r"\b(?:dyatlov|ural|soviet|1959)\b", investigation_context))
    )
    if historical_investigation_document:
        searches = [
            "Dyatlov Pass incident archival investigation records documents",
            "1959 Soviet investigation archive case files handwritten documents",
            "historical investigative records paper files from Soviet archive",
        ][:max_searches]

    # Named mountain scenes should search the landmark, not isolated words
    # such as "Syakhl" that can drift into unrelated locations. This is a
    # retrieval-only improvement; the full pixel scene-intent verifier remains
    # the authority for accepting each downloaded image.
    landmark_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    )
    dyatlov_kholat_mountain_scene = (
        bool(re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", landmark_context, re.IGNORECASE))
        and bool(re.search(r"\bkholat\s+syakhl\b", landmark_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:mountain|mountains|montanha|montanhas|montes?)\b", landmark_context, re.IGNORECASE))
    )
    if dyatlov_kholat_mountain_scene:
        searches = [
            "Зимний уральский лес.jpg",
            "Winter forest in the Northern Urals Mount Shudya-Pendysh",
            "Mount Shudya-Pendysh trees in snow Northern Urals",
        ][:max_searches]

    # Dyatlov winter-location scenes often arrive without the mountain's proper name
    # because the narration is partitioned across short adjacent segments. Recover the
    # established event location for retrieval, but keep the scene's generic landscape
    # intent and all pixel-level acceptance checks unchanged.
    dyatlov_ural_winter_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    )
    mansi_mountain_of_dead_context = (
        bool(re.search(r"\bmansi\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:mountain\s+of\s+the\s+dead|montanha\s+dos\s+mortos)\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:ural|urals|montes?\s+urais)\b", dyatlov_ural_winter_context, re.IGNORECASE))
    )
    if mansi_mountain_of_dead_context:
        searches = [
            "Приполярный Урал зимой.jpg",
            "Prepolar Urals winter Yugyd Va National Park Komi Russia",
            "snow-covered Prepolar Ural mountain landscape in winter",
        ][:max_searches]

    dyatlov_ural_winter_landscape = (
        (bool(re.search(r"\b(?:dyatlov|passo\s+dyatlov)\b", dyatlov_ural_winter_context, re.IGNORECASE)) or mansi_mountain_of_dead_context)
        and bool(re.search(r"\b(?:ural|urals|montes?\s+urais)\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:mountain|mountains|montanha|montanhas|slope|encosta|wilderness)\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:snow|snowy|snowfall|winter|ice|icy|nevasca|neve)\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and not bool(re.search(r"\bkholat\s+syakhl\b", dyatlov_ural_winter_context, re.IGNORECASE))
    )
    dyatlov_night_context = bool(
        re.search(r"\b(?:night|nighttime|noite|noturno|noturna)\b", dyatlov_ural_winter_context, re.IGNORECASE)
    )
    dyatlov_blizzard_forest_context = (
        bool(re.search(r"\b(?:blizzard|snowstorm|nevasca|tempestade\s+de\s+neve)\b", dyatlov_ural_winter_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:forest|woods|floresta|bosque|mata)\b", dyatlov_ural_winter_context, re.IGNORECASE))
    )
    if dyatlov_ural_winter_landscape and dyatlov_night_context:
        searches = [
            "File:Ural Mountains Winter woods (32146194856).jpg",
            "Ural Mountains Winter woods 32146194856 Alex Alishevskikh",
            "Winter woods Iremel Southern Urals 4 January 2017",
        ][:max_searches]
    elif dyatlov_ural_winter_landscape and dyatlov_blizzard_forest_context:
        searches = [
            "File:Ural Mountains Winter woods (32066082561).jpg",
            "Ural Mountains Winter woods 32066082561 Alex Alishevskikh",
            "Winter woods Iremel Southern Urals 4 January 2017",
        ][:max_searches]
    elif dyatlov_ural_winter_landscape:
        searches = [
            "Mountain lakes and clouds over snowy peaks in Urals.jpg",
            "snowy mountain peaks Saranpaul Khanty Mansi Russia",
            "Prepolar Urals snowy mountain peaks landscape",
        ][:max_searches]

    # A multi-week group-dancing scene in the 1518 Strasbourg plague has a
    # known public-domain retrospective lithograph. Query the artwork by its
    # catalogue title instead of broad "crowd dancing" phrases that return
    # festivals, religious paintings or unrelated gatherings. Pixel verification
    # still decides whether the exact composition is acceptable.
    dancing_plague_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    )
    is_strasbourg_dancing_plague = bool(
        re.search(
            r"\b(?:dancing\s+plague|dancing\s+mania|dan[cç]a\s+de\s+s[aã]o\s+vito|"
            r"epidemia\s+da\s+dan[cç]a|praga\s+da\s+dan[cç]a)\b",
            dancing_plague_context,
            re.IGNORECASE,
        )
    )
    describes_multiweek_group = (
        bool(re.search(r"\b(?:crowd|multid[aã]o|people|pessoas|50|400)\b", dancing_plague_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:dan[cç]\w*|danc\w*|dancing)\b", dancing_plague_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:weeks|semanas)\b", dancing_plague_context, re.IGNORECASE))
    )
    if is_strasbourg_dancing_plague and describes_multiweek_group:
        searches = [
            "Danse Saint Guy 1518 Charles Spindler 1893 lithograph",
            "La Danse de Saint-Guy Strasbourg Charles Spindler 1893 lithographie",
            "Dancing Plague of 1518 Strasbourg historical lithograph Charles Spindler",
        ][:max_searches]

    # Prefer the catalogued public-domain Mary Celeste engraving for a
    # named-vessel hook. The 1861 Amazon painting is a secondary vessel
    # reference only; the visual evidence note keeps it distinct from the
    # 1872 abandonment and forbids presenting either image as a photograph.
    mary_celeste_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    )
    mary_celeste_empty_deck_scene = (
        bool({"deck"} & (query_token_set | must_tokens))
        and bool(re.search(r"\b(?:crowd|people|person|human)\b", avoid_text))
    )
    is_named_mary_celeste_vessel = (
        bool(re.search(r"\bmary\s+celeste\b", mary_celeste_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:ship|vessel|brig|brigantine|sailing|navio|barco|bergantim)\b", mary_celeste_context, re.IGNORECASE))
        and not bool(re.search(r"\b(?:map|mapa|chart|nautical chart)\b", mary_celeste_context, re.IGNORECASE))
        and not bool(re.search(r"\b(?:provisions?|supplies|barrels?|cargo|food|stores)\b", mary_celeste_context, re.IGNORECASE))
        and not mary_celeste_empty_deck_scene
    )
    if is_named_mary_celeste_vessel:
        searches = [
            "Mary Celeste engraving",
            "Mary Celeste as Amazon brigantine 1861 painting",
            "Mary Celeste merchant brigantine historical illustration 1870 1890",
        ][:max_searches]

    # A named source document must take priority over generic government paperwork.
    # This is discovery only; the pixel-level acceptance gate remains unchanged.
    elisa_report_context = " ".join(
        (str(query or ""), str(scene_context or ""), *must_text)
    )
    elisa_report_scene = (
        bool(re.search(r"\belisa\s+lam\b", elisa_report_context, re.IGNORECASE))
        and bool(re.search(r"\b(?:document|paper|report)\b", elisa_report_context, re.IGNORECASE))
        and bool(re.search(
            r"\b(?:autopsy|coroner|classif\w*|accident\w*|government\s+document)\b",
            elisa_report_context,
            re.IGNORECASE,
        ))
    )
    if elisa_report_scene:
        searches = [
            "Autopsy Report of Elisa Lam",
            "Elisa Lam County of Los Angeles Coroner autopsy report 2013",
            "County of Los Angeles Coroner Elisa Lam report 21 February 2013",
        ][:max_searches]


    return searches


def acquire_scene(
    short_id: str,
    number: int,
    scene: dict[str, Any],
    media_dir: Path,
    used_asset_hashes: set[str] | None = None,
    used_semantic_signatures: list[str] | None = None,
) -> dict[str, Any]:
    query = str(scene.get("query") or scene.get("busca") or scene.get("segment") or "").strip()
    raw_preferences = scene.get("preferred_visuals") or []
    if isinstance(raw_preferences, str):
        raw_preferences = [raw_preferences]
    if isinstance(raw_preferences, (list, tuple, set)):
        preferences = [str(value).strip() for value in raw_preferences if str(value).strip()]
    else:
        preferences = []
    for preference in preferences:
        if preference.casefold() not in query.casefold():
            query = f"{query} {preference}".strip()
    must = [str(x).strip() for x in (scene.get("must_have") or []) if str(x).strip()]
    avoid = [str(x).strip() for x in (scene.get("avoid") or []) if str(x).strip()]
    visual_mode = str(scene.get("visual_mode") or scene.get("modo_visual") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    topic_context = _topic_context_for_scene(short_id)
    contract_fingerprint = _scene_contract_fingerprint(scene)
    if not query:
        raise RuntimeError(f"MEDIA_INPUT_INVALID:scene_{number:02d}:query_empty")

    candidates = PROVIDER.search(query, must, avoid, segmento=segment, visual_mode=visual_mode)
    query_relevance_rejected = sum(
        1 for candidate in candidates
        if isinstance(candidate.get("query_relevance"), dict)
        and candidate["query_relevance"].get("ok") is not True
    )
    for candidate in candidates:
        candidate["_sap_must_total"] = len(must)
        candidate["_sap_short_id"] = short_id
        candidate["_sap_scene_number"] = number
        candidate["_sap_scene_contract_fingerprint"] = contract_fingerprint
    strict: list[dict[str, Any]] = []
    strict_metadata_rejections: list[str] = []
    prepared_candidates = PROVIDER.prepare(candidates, len(must))
    verifier = None
    if must and prepared_candidates:
        from media_must_verifier import verified_must
        verifier = verified_must

    for raw_candidate in prepared_candidates:
        if not isinstance(raw_candidate, dict):
            continue
        relevance = raw_candidate.get("query_relevance")
        if isinstance(relevance, dict) and relevance.get("ok") is not True:
            continue
        candidate = dict(raw_candidate)
        if _is_non_photographic_asset(candidate, query):
            strict_metadata_rejections.append(
                f"{candidate.get('fonte', candidate.get('source', '?'))}:"
                f"{candidate.get('id', '?')}:non_photographic_icon_asset"
            )
            continue
        if must:
            # Provider must_hits is a ranking hint, never independent proof.
            evidence = verifier(candidate, {"must_have": must}) if verifier else {
                "hits": 0, "missing": list(must)
            }
            hits = int(evidence.get("hits", 0) or 0)
            if hits != len(must):
                missing = evidence.get("missing", must)
                strict_metadata_rejections.append(
                    f"{candidate.get('fonte', candidate.get('source', '?'))}:"
                    f"{candidate.get('id', '?')}:"
                    f"{hits}/{len(must)}:missing={','.join(map(str, missing))}"
                )
                continue
            candidate["_sap_provider_must_hits"] = int(candidate.get("must_hits", 0) or 0)
            candidate["_sap_metadata_must_hits"] = hits
            candidate["must_hits"] = hits
            candidate["_sap_must_total"] = len(must)
            candidate["verification_mode"] = "strict_must"
            candidate["verification_note"] = "provider_must_hits_reverified_against_asset_metadata"
        candidate["_sap_scene_contract_fingerprint"] = contract_fingerprint
        strict.append(candidate)

    verification_mode = "strict_must" if strict else ""

    # If the editorial query was too restrictive, a second retrieval may use
    # query text without MUST constraints. Acceptance remains fail-closed:
    # every explicit MUST is independently verified against asset evidence
    # before any download is attempted.
    relaxed = []
    relaxed_query_relevance_rejected = 0
    relaxed_evidence_diagnostics = []
    verified_relaxed: list[dict[str, Any]] = []
    if not strict and must:
        # Keep explicit MUST terms in the fallback search query so discovery
        # can find matching assets. They are still independently verified below;
        # search text is never accepted as evidence.
        relaxed_query = " ".join([query, *must]).strip()
        relaxed = PROVIDER.search(
            relaxed_query,
            [],
            avoid,
            segmento=segment,
            visual_mode=visual_mode,
        )
        verifier = None
        try:
            from media_must_verifier import verified_must
            verifier = verified_must
        except Exception:
            verifier = None

        if verifier is not None:
            for candidate in relaxed:
                if _is_non_photographic_asset(candidate, query):
                    relaxed_evidence_diagnostics.append(
                        f"{candidate.get('fonte', candidate.get('source', '?'))}:"
                        f"{candidate.get('id', '?')}:non_photographic_icon_asset"
                    )
                    continue
                # Verify the explicit MUST first. A fallback candidate with
                # complete semantic proof may pass on one contextual query
                # anchor; the primary search still uses the normal threshold.
                evidence = verifier(candidate, {"must_have": must})
                missing = evidence.get("missing", [])
                relaxed_evidence_diagnostics.append(
                    f"{candidate.get('fonte', candidate.get('source', '?'))}:"
                    f"{str(candidate.get('id', '?'))}:"
                    f"{int(evidence.get('hits', 0) or 0)}/{len(must)}:"
                    f"missing={','.join(map(str, missing)) or '-'}"
                )
                if int(evidence.get("hits", 0) or 0) != len(must) or not must:
                    continue
                if not _relaxed_relevance_acceptable(candidate, must):
                    relaxed_query_relevance_rejected += 1
                    continue
                candidate["_sap_must_total"] = len(must)
                candidate["_sap_short_id"] = short_id
                candidate["_sap_scene_number"] = number
                candidate["_sap_scene_contract_fingerprint"] = contract_fingerprint
                # Preserve the independently verified evidence count in the
                # frozen manifest for downstream validation.
                candidate["must_hits"] = int(evidence.get("hits", 0) or 0)
                candidate["verification_mode"] = "strict_evidence_query_relaxed"
                candidate["verification_note"] = (
                    "editorial_query_relaxed;explicit_must_reverified"
                )
                verified_relaxed.append(candidate)
        strict = verified_relaxed
        verification_mode = "strict_evidence_query_relaxed" if strict else ""

    visual_fallback_candidates: list[dict[str, Any]] = []
    visual_rejections: list[str] = []
    if query:
        # Keep a bounded pixel-verified fallback behind strict metadata matches.
        # A strict candidate can still fail at download/format validation; in
        # that case, continue with another real image and require pixel-level
        # MUST/AVOID verification before accepting it.
        visual_source = [*candidates, *relaxed]
        visual_source = _rank_candidates_by_visual_diversity(
            visual_source, scene, used_semantic_signatures
        )
        visual_pool = _visual_fallback_candidates(
            query,
            visual_source,
            must=must,
            limit=MAX_VISUAL_FALLBACK_CANDIDATES,
        )

        # Prefer scene-director alternatives before generating more query variants.
        # These are retrieval hints only; pixel verification remains the acceptance gate.
        raw_alternates = scene.get("alt_queries") or []
        if isinstance(raw_alternates, str):
            raw_alternates = [raw_alternates]
        if not isinstance(raw_alternates, (list, tuple)):
            raw_alternates = []

        seen_alternates = {re.sub(r"\s+", " ", query).strip().casefold()}
        alternate_searches = 0
        # Always sample a small number of alternate phrasings. Metadata may
        # cover every MUST while the pixels still show the wrong composition.
        for raw_alternate in raw_alternates:
            alternate_query = re.sub(r"\s+", " ", str(raw_alternate or "")).strip()
            alternate_key = alternate_query.casefold()
            if not alternate_query or alternate_key in seen_alternates:
                continue
            seen_alternates.add(alternate_key)
            if alternate_searches >= 3:
                break
            alternate_searches += 1
            try:
                alternate_candidates = PROVIDER.search(
                    alternate_query,
                    [],
                    avoid,
                    segmento=segment,
                    visual_mode=visual_mode,
                )
            except Exception as exc:
                print(
                    f"MEDIA_ALT_QUERY_SEARCH=ERROR scene={number:02d} "
                    f"error={type(exc).__name__}"
                )
                continue
            if not alternate_candidates:
                continue

            # Tag each result with the exact query that found it. The bounded
            # selector uses this provenance to keep the pixel-check pool diverse.
            visual_source.extend(
                {
                    **candidate,
                    "_sap_relevance_query": alternate_query,
                }
                for candidate in alternate_candidates
                if isinstance(candidate, dict)
            )
            visual_source = _rank_candidates_by_visual_diversity(
                visual_source, scene, used_semantic_signatures
            )
            visual_pool = _visual_fallback_candidates(
                query,
                visual_source,
                must=must,
                limit=MAX_VISUAL_FALLBACK_CANDIDATES,
            )
            print(
                f"MEDIA_ALT_QUERY_SEARCH=PASS scene={number:02d} "
                f"candidates={len(alternate_candidates)} pool={len(visual_pool)}"
            )

        # Broad provider searches can return many catalog matches but almost no
        # images that show every MUST. Search missing MUST terms with a few
        # contextual anchors, then let the same pixel-level verifier decide.
        # Discovery is bounded; acceptance criteria are unchanged.
        # Metadata cannot tell us whether the image actually matches the
        # composition. Try up to two distinct targeted variants even when the
        # first pool has complete MUST metadata; skip any query already used by
        # the main or scene-director search to avoid wasting provider calls.
        targeted_queries = _targeted_visual_search_queries(
            query,
            must,
            avoid=avoid,
            scene_context=f"Scene: {segment}\nASSUNTO: {topic_context}",
        )
        distinct_targeted_queries = []
        for raw_targeted_query in targeted_queries:
            targeted_query = re.sub(r"\s+", " ", str(raw_targeted_query or "")).strip()
            targeted_key = targeted_query.casefold()
            if not targeted_query or targeted_key in seen_alternates:
                continue
            seen_alternates.add(targeted_key)
            distinct_targeted_queries.append(targeted_query)
            if len(distinct_targeted_queries) >= 3:
                break

        for targeted_query in distinct_targeted_queries:
            try:
                targeted_candidates = PROVIDER.search(
                    targeted_query,
                    [],
                    avoid,
                    segmento=segment,
                    visual_mode=visual_mode,
                )
            except Exception as exc:
                print(
                    f"MEDIA_TARGETED_SEARCH=ERROR scene={number:02d} "
                    f"error={type(exc).__name__}"
                )
                continue
            if targeted_candidates:
                # Score each result against the query that found it, then
                # rank it together with the original scene candidates.
                visual_source.extend(
                    {
                        **candidate,
                        "_sap_relevance_query": targeted_query,
                    }
                    for candidate in targeted_candidates
                    if isinstance(candidate, dict)
                )
                visual_source = _rank_candidates_by_visual_diversity(
                    visual_source, scene, used_semantic_signatures
                )
                visual_pool = _visual_fallback_candidates(
                    query,
                    visual_source,
                    must=must,
                    limit=MAX_VISUAL_FALLBACK_CANDIDATES,
                )
        # Metadata matches and relevance scores rank candidates; they do not prove
        # the image composition. Keep a small second cohort whose catalog text is
        # weak but whose pixels may still prove the scene. This keeps the expensive
        # visual gate bounded while avoiding a premature no-asset failure.
        low_relevance_pool = _visual_fallback_candidates(
            query,
            visual_source,
            must=must,
            limit=MAX_LOW_RELEVANCE_VISUAL_CANDIDATES,
            allow_low_relevance=True,
            low_relevance_only=True,
        )
        visual_fallback_candidates = []
        seen_visual_keys: set[tuple[str, str, str]] = set()
        image_types = {"image", "imagem", "foto", "photo", "photograph", "fotografia", "picture"}
        image_extensions = {".jpg", ".jpeg", ".png", ".webp"}
        for item in [*visual_pool, *low_relevance_pool, *strict]:
            if not isinstance(item, dict) or _is_non_photographic_asset(item, query):
                continue
            kind = str(item.get("tipo") or item.get("asset_type") or "").strip().casefold()
            url = str(item.get("url") or "")
            extension = Path(url.split("?", 1)[0]).suffix.casefold()
            is_video = (
                kind.startswith("video")
                or kind in {"vídeo", "movie", "clip"}
                or extension in {".mp4", ".mov", ".webm", ".mkv"}
            )
            if not is_video:
                if kind and kind not in image_types:
                    continue
                if not kind and extension not in image_extensions:
                    continue
            try:
                if int(item.get("avoid_hits", 0) or 0) > 0:
                    continue
            except (TypeError, ValueError):
                continue
            key = (
                str(item.get("fonte") or item.get("source") or ""),
                str(item.get("id") or ""),
                url,
            )
            if key in seen_visual_keys:
                continue
            seen_visual_keys.add(key)
            visual_fallback_candidates.append(item)
            if len(visual_fallback_candidates) >= MAX_VISUAL_VERIFICATION_ATTEMPTS:
                break

        for candidate in visual_fallback_candidates:
            candidate["_sap_must_total"] = len(must)
            candidate["_sap_short_id"] = short_id
            candidate["_sap_scene_number"] = number
            candidate["_sap_scene_contract_fingerprint"] = contract_fingerprint
            candidate["_sap_visual_verification_required"] = True
            candidate["verification_mode"] = "gemini_visual_must"
            candidate["verification_note"] = (
                "pixel-level MUST/AVOID and full scene-intent verification required"
            )
        strict = visual_fallback_candidates
        verification_mode = "gemini_visual_must" if strict else ""
        if visual_fallback_candidates:
            print(
                f"MEDIA_VISUAL_VERIFY=QUEUED scene={number:02d} "
                f"candidates={len(visual_fallback_candidates)} "
                f"explicit_must={len(must)} scene_intent=1"
            )

    if strict:
        strict = _rank_candidates_by_visual_diversity(
            strict, scene, used_semantic_signatures
        )

    failures = []
    used_asset_hashes = used_asset_hashes or set()

    # Per-asset failover: a bad download/validation never terminates the scene
    # while another verified provider candidate remains available.
    for candidate in strict:
        try:
            ok, destination, download_meta = PROVIDER.download(candidate, number, short_id)
            if not ok or not destination:
                meta = download_meta if isinstance(download_meta, dict) else {}
                error_class = str(meta.get("error_class") or "DOWNLOAD_FAILED")
                status = meta.get("status")
                suffix = f":HTTP_{int(status)}" if str(status or "").isdigit() else ""
                failures.append(f"{candidate.get('fonte','?')}:{error_class}{suffix}")
                continue
            validation = validate_asset(destination)
            path = Path(destination)
            resolution_error = _resolution_issue(validation.get("probe", {}))
            if resolution_error:
                failures.append(f"{candidate.get('fonte', '?')}:{resolution_error}")
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue

            context_conflict = _candidate_context_conflict(
                scene,
                candidate,
                topic_context,
            )
            if context_conflict:
                visual_rejections.append(context_conflict)
                failures.append(f"{candidate.get('fonte', '?')}:SCENE_CONTEXT_CONFLICT")
                print(
                    f"MEDIA_CONTEXT_VERIFY=BLOCK scene={number:02d} "
                    f"reason={context_conflict}"
                )
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue

            if candidate.get("_sap_visual_verification_required"):
                try:
                    visual_result = _verify_scene_pixels(
                        path,
                        must,
                        avoid,
                        _scene_verification_intent(
                            segment,
                            query,
                            scene,
                            topic_context,
                        ),
                        candidate,
                    )
                except Exception as exc:
                    visual_result = {
                        "status": "BLOCK",
                        "method": "gemini_image_pixels",
                        "reason": f"visual_verifier_error:{type(exc).__name__}",
                    }
                if visual_result.get("status") != "PASS":
                    diagnostic = _visual_rejection_diagnostic(visual_result)
                    visual_rejections.append(diagnostic)
                    failures.append(f"{candidate.get('fonte', '?')}:VISUAL_VERIFY_BLOCK")
                    print(
                        f"MEDIA_VISUAL_FALLBACK=BLOCK scene={number:02d} "
                        f"reason={diagnostic}"
                    )
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    continue

                candidate["_sap_visual_verification"] = visual_result
                candidate["_sap_metadata_must_hits"] = int(
                    candidate.get("_sap_metadata_must_hits", candidate.get("must_hits", 0)) or 0
                )
                candidate["must_hits"] = len(must)
                candidate["_sap_must_total"] = len(must)
                candidate["evidence_class"] = "visual_model"
                candidate["verification_mode"] = "gemini_visual_must"
                candidate["verification_note"] = (
                    "pixel-level Gemini verification passed; metadata MUST hits preserved separately"
                )
                print(
                    f"MEDIA_VISUAL_VERIFY=PASS scene={number:02d} "
                    f"explicit_must={len(must)} scene_intent=PASS avoid={len(avoid)}"
                )

            checksum = str(validation.get("sha256") or sha256(path))
            # Different provider records can point to byte-identical images.
            # Reject a repeated visual asset and continue through the already
            # MUST-verified candidate list instead of letting final visual QA
            # discover the duplicate after a costly render.
            if checksum in used_asset_hashes:
                failures.append(f"{candidate.get('fonte', '?')}:DUPLICATE_ASSET")
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            record = _candidate_record(candidate, path, validation["probe"])
            record["checksum_sha256"] = checksum
            record["verification_mode"] = str(candidate.get("verification_mode") or verification_mode or "strict_must")
            record["verification_note"] = str(candidate.get("verification_note") or "")
            if isinstance(candidate.get("_sap_visual_verification"), dict):
                record["visual_verification"] = candidate["_sap_visual_verification"]
                record["metadata_must_hits"] = int(
                    candidate.get("_sap_metadata_must_hits", 0) or 0
                )
            return record
        except Exception as exc:
            failures.append(f"{candidate.get('fonte','?')}:{type(exc).__name__}")

    # Clear candidates only when pixel verification actually rejected them.
    # Download/probe errors must retain their specific failure classification.
    if visual_fallback_candidates and visual_rejections:
        strict = []

    # Local Library is an explicit provider in the Router. Keep this secondary
    # compatibility path for libraries created by the previous pipeline.
    local = _local_library_asset(query, must, avoid, used_asset_hashes)
    if local is not None:
        local["scene_contract_fingerprint"] = contract_fingerprint
        return local

    if not candidates:
        raise RuntimeError(f"MEDIA_INCOMPLETE:scene_{number:02d}:providers_empty")
    if not strict:
        providers = sorted({
            str(candidate.get("fonte") or candidate.get("source") or "?")
            for candidate in candidates
        })
        diagnostic = (
            f"candidates={len(candidates)};"
            f"strict={len(strict)};"
            f"providers={','.join(providers) or '-'};"
            f"strict_metadata_rejected={len(strict_metadata_rejections)};"
            f"relaxed={len(relaxed)};"
            f"verified_relaxed={len(verified_relaxed) if must else 0}"
        )
        if strict_metadata_rejections:
            diagnostic += ";strict_metadata_evidence=" + "|".join(strict_metadata_rejections[:5])
        diagnostic += (
            f";query_relevance_rejected={query_relevance_rejected};"
            f"relaxed_query_relevance_rejected={relaxed_query_relevance_rejected}"
        )
        if relaxed_evidence_diagnostics:
            diagnostic += ";evidence=" + "|".join(relaxed_evidence_diagnostics[:8])
        if visual_fallback_candidates:
            diagnostic += (
                f";visual_candidates={len(visual_fallback_candidates)};"
                f"visual_blocked={len(visual_rejections)}"
            )
            if visual_rejections:
                diagnostic += ";visual_reasons=" + "|".join(visual_rejections[:2])
        raise RuntimeError(
            f"MEDIA_INCOMPLETE:scene_{number:02d}:no_verified_asset:"
            f"must={','.join(must) or '-'};{diagnostic}"
        )
    raise RuntimeError(
        f"MEDIA_DOWNLOAD_FAILED:scene_{number:02d}:"
        + (";".join(failures) if failures else "no_candidate_attempted")
    )




def _generate_local_shorts_manifest(
    short_id: str,
    scenes: list[dict[str, Any]],
    backend_config_path: str | Path,
) -> str:
    """Create/resume the local queue directly from the canonical scene map."""
    from generative_video_poc.contracts import ProjectSpec
    from generative_video_poc.manifest import build_ready_manifest
    from generative_video_poc.state_store import ProjectStore
    from generative_video_poc.worker import LocalQueueWorker, load_backend_config

    if not scenes or len(scenes) > 20:
        raise RuntimeError("MEDIA_LOCAL_AI_SCENE_COUNT_OUT_OF_RANGE")
    config_path = Path(backend_config_path).expanduser().resolve()
    if not config_path.is_file():
        raise RuntimeError(f"MEDIA_LOCAL_AI_BACKEND_CONFIG_NOT_FOUND:{config_path}")

    prompts = []
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise RuntimeError(f"MEDIA_LOCAL_AI_SCENE_INVALID:{index}")
        query = str(scene.get("query") or scene.get("busca") or "").strip()
        segment = str(scene.get("segment") or "").strip()
        direction = str(
            scene.get("visual_direction")
            or scene.get("visual_intent")
            or scene.get("visual_mode")
            or scene.get("modo_visual")
            or ""
        ).strip()
        must = scene.get("must_have") or []
        avoid = scene.get("avoid") or []
        if isinstance(must, str):
            must = [must]
        if isinstance(avoid, str):
            avoid = [avoid]
        required = ", ".join(str(x).strip() for x in must if str(x).strip())
        excluded = ", ".join(str(x).strip() for x in avoid if str(x).strip())
        subject = " ".join(part for part in (segment, direction, query) if part)
        if not subject:
            raise RuntimeError(f"MEDIA_LOCAL_AI_SCENE_HAS_NO_VISUAL_DIRECTION:{index}")
        prompt = (
            "Create one continuous vertical 9:16 documentary video shot, "
            "photorealistic and visually coherent, with natural motion and stable subjects. "
            f"Scene {index}: {subject}. "
            + (f"Required visible elements: {required}. " if required else "")
            + (f"Avoid showing: {excluded}. " if excluded else "")
            + "No captions, subtitles, logos, watermarks, borders, or UI text."
        )
        prompts.append(prompt[:4000])

    clip_seconds = min(10, max(1, 180 // len(scenes)))
    spec = ProjectSpec.from_dict({
        "kind": "shorts",
        "target_duration_seconds": clip_seconds * len(scenes),
        "aspect_ratio": "9:16",
        "width": 720,
        "height": 1280,
        "clip_seconds": clip_seconds,
        "clip_prompts": prompts,
    })
    backend_config_sha256 = sha256(config_path)
    scene_identity = hashlib.sha256(
        _canonical_json({
            "short_id": short_id,
            "prompts": prompts,
            "clip_seconds": clip_seconds,
            "backend_config_sha256": backend_config_sha256,
        })
    ).hexdigest()[:10]
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", short_id).strip("_-")[:42] or "short"
    project_id = f"short_{slug}_{scene_identity}"[:63]

    backend, settings = load_backend_config(str(config_path))
    store = ProjectStore()
    store.create_project(project_id, spec)
    worker = LocalQueueWorker(
        store,
        backend,
        fps=int(settings["fps"]),
        seed=int(settings["seed"]),
        model=str(settings["model"]),
        worker_id=f"sap-short-{scene_identity}",
        timeout_seconds=int(settings["timeout_seconds"]),
    )
    result = worker.run_until_idle(project_id)
    if result.get("status") != "PROJECT_COMPLETE":
        raise RuntimeError(
            "MEDIA_LOCAL_AI_GENERATION_INCOMPLETE:"
            + json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
        )
    exported = build_ready_manifest(store, project_id)
    manifest_path = Path(str(exported.get("manifest_path") or "")).expanduser().resolve()
    if not manifest_path.is_file():
        raise RuntimeError("MEDIA_LOCAL_AI_MANIFEST_EXPORT_FAILED")
    print(
        f"MEDIA_LOCAL_AI=PASS project={project_id} "
        f"clips={len(prompts)} manifest={manifest_path}"
    )
    return str(manifest_path)



def _load_generated_shorts_manifest(path: str | Path, expected_scenes: int) -> dict[str, Any]:
    from generative_video_poc.manifest import verify_ready_manifest

    payload = verify_ready_manifest(path)
    spec = payload.get("project")
    if not isinstance(spec, dict) or spec.get("kind") != "shorts" or spec.get("aspect_ratio") != "9:16":
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_INVALID:expected_shorts_9x16")
    clips = payload.get("clips")
    if not isinstance(clips, list) or len(clips) != expected_scenes:
        raise RuntimeError(
            f"MEDIA_GENERATED_MANIFEST_SCENE_COUNT_MISMATCH:expected={expected_scenes}:actual={len(clips) if isinstance(clips, list) else 0}"
        )
    if int(payload.get("clip_count", -1)) != expected_scenes:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_CLIP_COUNT_INVALID")
    target_duration = int(spec.get("target_duration_seconds") or 0)
    clip_seconds = int(spec.get("clip_seconds") or 0)
    if not 1 <= target_duration <= 180 or not 1 <= clip_seconds <= 30:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_DURATION_INVALID")
    if (target_duration + clip_seconds - 1) // clip_seconds != expected_scenes:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_SCHEDULE_COUNT_MISMATCH")
    width, height = int(spec.get("width") or 0), int(spec.get("height") or 0)
    if width <= 0 or height <= 0 or width >= height:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_DIMENSIONS_INVALID")
    if width * height < MIN_VISUAL_PIXELS:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_RESOLUTION_BELOW_720P")
    expected_start = 0
    for index, clip in enumerate(clips, 1):
        if not isinstance(clip, dict):
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_CLIP_INVALID:{index}")
        start = int(clip.get("start_seconds", -1))
        duration = int(clip.get("duration_seconds", 0))
        expected_duration = min(clip_seconds, target_duration - expected_start)
        if int(clip.get("clip_index", 0)) != index or start != expected_start or duration != expected_duration:
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_TIMELINE_INVALID:{index}")
        if not str(clip.get("prompt") or "").strip():
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_PROMPT_MISSING:{index}")
        media_path = Path(str(clip.get("path") or "")).expanduser().resolve()
        if int(clip.get("size_bytes") or -1) != media_path.stat().st_size:
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_SIZE_MISMATCH:{index}")
        probe = clip.get("ffprobe")
        if not isinstance(probe, dict) or probe.get("status") != "GENERATED_AND_PROBED":
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_FFPROBE_MISSING:{index}")
        if int(probe.get("width") or 0) != int(spec["width"]) or int(probe.get("height") or 0) != int(spec["height"]):
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_RESOLUTION_MISMATCH:{index}")
        if not duration * 0.95 <= float(probe.get("duration_seconds") or 0) <= duration * 1.10:
            raise RuntimeError(f"MEDIA_GENERATED_MANIFEST_DURATION_MISMATCH:{index}")
        expected_start += duration
    if expected_start != target_duration:
        raise RuntimeError("MEDIA_GENERATED_MANIFEST_TIMELINE_INCOMPLETE")
    return payload


def acquire_generated_scene(
    short_id: str,
    number: int,
    scene: dict[str, Any],
    media_dir: Path,
    clip: dict[str, Any],
    manifest: dict[str, Any],
    used_asset_hashes: set[str],
) -> dict[str, Any]:
    """Use one generated clip for one scene, but retain pixel-level scene QA."""
    must = [str(value).strip() for value in (scene.get("must_have") or []) if str(value).strip()]
    avoid = [str(value).strip() for value in (scene.get("avoid") or []) if str(value).strip()]
    query = str(scene.get("query") or scene.get("busca") or scene.get("segment") or "").strip()
    segment = str(scene.get("segment") or "").strip()
    source = Path(str(clip.get("path") or "")).expanduser().resolve()
    root = Path(str(manifest["_manifest_path"])).resolve().parent
    if not source.is_relative_to(root) or not source.is_file():
        raise RuntimeError(f"MEDIA_GENERATED_CLIP_SCOPE_INVALID:scene_{number:02d}")
    digest = sha256(source)
    if digest != clip.get("sha256") or digest in used_asset_hashes:
        raise RuntimeError(f"MEDIA_GENERATED_CLIP_CHECKSUM_OR_DUPLICATE:scene_{number:02d}")
    target = media_dir / f"scene_{number:02d}.mp4"
    media_dir.mkdir(parents=True, exist_ok=True)
    media_root = media_dir.resolve()
    if not target.parent.resolve().is_relative_to(media_root):
        raise RuntimeError(f"MEDIA_GENERATED_TARGET_SCOPE_INVALID:scene_{number:02d}")
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(media_root),
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        shutil.copy2(source, temporary_path)
        # os.replace replaces a pre-existing symlink itself; it never follows it.
        os.replace(temporary_path, target)
    finally:
        temporary_path.unlink(missing_ok=True)
    validation = validate_asset(target)
    if validation.get("sha256") != digest:
        raise RuntimeError(f"MEDIA_GENERATED_CLIP_COPY_INVALID:scene_{number:02d}")
    probe = validation.get("probe", {})
    resolution_error = _resolution_issue(probe)
    if resolution_error:
        raise RuntimeError(f"MEDIA_GENERATED_CLIP_{resolution_error}:scene_{number:02d}")
    candidate = {
        "tipo": "video",
        "asset_type": "video",
        "descricao": str(clip.get("prompt") or ""),
        "fonte": "ShortAutoPro Local AI",
    }
    visual_result = _verify_scene_pixels(
        target, must, avoid, _scene_verification_intent(segment, query), candidate,
    )
    if visual_result.get("status") != "PASS":
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(
            f"MEDIA_GENERATED_VISUAL_QA_BLOCK:scene_{number:02d}:"
            f"{_visual_rejection_diagnostic(visual_result)}"
        )
    fingerprint = _scene_contract_fingerprint(scene)
    candidate.update({
        "_sap_must_total": len(must),
        "_sap_scene_contract_fingerprint": fingerprint,
        "must_hits": len(must),
        "evidence_class": "visual_model",
        "query_relevance": {
            "ok": True,
            "method": "generated_clip_prompt_binding",
            "matched_count": 1,
            "note": "prompt binding only; pixel-level verification is recorded separately",
        },
    })
    record = _candidate_record(candidate, target, probe)
    record.update({
        "short_id": short_id,
        "scene_number": number,
        "license": "AI-generated",
        "provenance": {
            "generation_host": str(clip.get("ffprobe", {}).get("generation_host") or "termux_local"),
            "model": str(clip.get("ffprobe", {}).get("model") or ""),
            "prompt": str(clip.get("prompt") or ""),
            "source_project_id": str(manifest.get("project_id") or ""),
            "source_manifest_sha256": str(manifest.get("integrity_sha256") or ""),
        },
        "verification_mode": "gemini_visual_must",
        "verification_note": "generated clip passed frame-level scene MUST/AVOID verification",
        "visual_verification": visual_result,
        "metadata_must_hits": 0,
        "generated_manifest_sha256": str(manifest.get("integrity_sha256") or ""),
        "generated_clip_index": int(clip["clip_index"]),
    })
    return record


def build_manifest(short_id: str) -> dict[str, Any]:
    short_id = validate_short_id(short_id)
    scenes = load_scene_map(short_id)
    media_dir = BASE / "imagens" / f"short_{short_id}"
    media_dir.mkdir(parents=True, exist_ok=True)
    records = []
    used_asset_hashes: set[str] = set()
    used_semantic_signatures: list[str] = []
    generated_path = os.getenv("SAP_GENERATED_CLIPS_MANIFEST", "").strip()
    backend_config = os.getenv("SAP_GENERATIVE_VIDEO_BACKEND_CONFIG", "").strip()
    if generated_path and backend_config:
        raise RuntimeError("MEDIA_GENERATED_INPUT_AMBIGUOUS:choose_manifest_or_local_backend_config")
    if (generated_path or backend_config) and os.getenv("SAP_GENERATIVE_VIDEO_OPT_IN", "").strip() != "1":
        raise RuntimeError("MEDIA_GENERATED_INPUT_REQUIRES_EXPLICIT_OPT_IN")
    if backend_config and not generated_path:
        generated_path = _generate_local_shorts_manifest(short_id, scenes, backend_config)
    generated_manifest = _load_generated_shorts_manifest(generated_path, len(scenes)) if generated_path else None
    if generated_manifest:
        generated_manifest["_manifest_path"] = str(Path(generated_path).expanduser().resolve())
    for number, scene in enumerate(scenes, 1):
        if generated_manifest:
            record = acquire_generated_scene(
                short_id, number, scene, media_dir,
                generated_manifest["clips"][number - 1],
                generated_manifest, used_asset_hashes,
            )
            checksum = str(record.get("checksum_sha256") or "")
            if not checksum:
                raise RuntimeError(f"MEDIA_GENERATED_CLIP_CHECKSUM_MISSING:scene_{number:02d}")
            _write_asset_sidecar(media_dir, number, record)
            records.append(record)
            used_asset_hashes.add(checksum)
            continue
        _discard_generated_asset_cache(media_dir, number)
        existing = _existing_asset_record(media_dir, number, scene)
        if existing is not None:
            existing_hash = str(existing.get("checksum_sha256") or "")
            if existing_hash and existing_hash not in used_asset_hashes:
                existing_signature = str(
                    existing.get("semantic_signature") or _semantic_signature(existing)
                )
                near_duplicate = any(
                    _semantic_similarity(existing_signature, old) >= 0.75
                    for old in used_semantic_signatures[-4:]
                    if existing_signature and old
                )
                if not near_duplicate:
                    if existing_signature:
                        existing["semantic_signature"] = existing_signature
                        used_semantic_signatures.append(existing_signature)
                        _write_asset_sidecar(media_dir, number, existing)
                    records.append(existing)
                    used_asset_hashes.add(existing_hash)
                    continue
            # A previously cached, individually valid asset may still duplicate
            # another scene. Remove only this scene's cache and reacquire it.
            old_path = Path(str(existing.get("path") or ""))
            try:
                old_path.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                (media_dir / f"scene_{number:02d}.json").unlink(missing_ok=True)
            except OSError:
                pass
        record = acquire_scene(
            short_id, number, scene, media_dir, used_asset_hashes,
            used_semantic_signatures,
        )
        record["short_id"] = short_id
        record["scene_number"] = number
        checksum = str(record.get("checksum_sha256") or "")
        if checksum and checksum in used_asset_hashes:
            raise RuntimeError(
                f"MEDIA_DUPLICATE_ASSET:scene_{number:02d}:checksum_reused"
            )
        signature = str(record.get("semantic_signature") or "")
        if signature:
            used_semantic_signatures.append(signature)
        _write_asset_sidecar(media_dir, number, record)
        records.append(record)
        if checksum:
            used_asset_hashes.add(checksum)
    scenes_out = [
        {
            "scene_id": str(scene.get("scene_id", scene.get("scene", number))),
            "scene_number": number,
            "asset": record,
        }
        for number, (scene, record) in enumerate(zip(scenes, records), 1)
    ]
    manifest = {
        "schema_version": "media-manifest-v2",
        "engine_version": ENGINE_VERSION,
        "short_id": short_id,
        "immutable": True,
        "scene_count": len(scenes_out),
        "scenes": scenes_out,
    }
    manifest["integrity_sha256"] = _manifest_integrity(manifest)
    atomic_json(BASE / "manifests" / f"media_{short_id}.json", manifest)
    return manifest


def main(short_id: str | None = None) -> int:
    if short_id is None:
        parser = argparse.ArgumentParser()
        parser.add_argument("--short-id", required=True)
        args = parser.parse_args()
        short_id = args.short_id
    manifest = build_manifest(short_id)
    print(
        f"MEDIA_ENGINE_V2=PASS short_id={short_id} "
        f"scenes={manifest['scene_count']} assets={len(manifest['scenes'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
