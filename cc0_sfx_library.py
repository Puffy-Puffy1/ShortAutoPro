#!/usr/bin/env python3
"""CC0-only local SFX library with checksum and path-scope validation."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

AUDIO_EXTENSIONS = {".wav", ".mp3", ".ogg", ".m4a", ".flac"}
CC0_LICENSES = {"CC0-1.0", "CC0"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_library(base_dir: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    root = (base_dir / "assets" / "sfx").resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return {}, []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [f"manifest_invalid:{type(exc).__name__}"]
    sounds = data.get("sounds", []) if isinstance(data, dict) else []
    if not isinstance(sounds, list):
        return {}, ["sounds_not_list"]
    result: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for index, item in enumerate(sounds, 1):
        if not isinstance(item, dict):
            issues.append(f"sound_{index}_invalid")
            continue
        kind = str(item.get("type") or "").strip().lower()
        if not kind:
            issues.append(f"sound_{index}_missing_type")
            continue
        if str(item.get("license") or "").upper() not in CC0_LICENSES:
            issues.append(f"sound_{index}_not_cc0")
            continue
        raw_path = str(item.get("file") or "").strip()
        candidate = (root / raw_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            issues.append(f"sound_{index}_path_outside_library")
            continue
        if candidate.suffix.lower() not in AUDIO_EXTENSIONS or not candidate.is_file():
            issues.append(f"sound_{index}_file_missing_or_invalid")
            continue
        try:
            expected = str(item.get("sha256") or "").lower()
            actual = _sha256(candidate)
            if not expected or actual != expected:
                issues.append(f"sound_{index}_checksum_mismatch")
                continue
        except OSError:
            issues.append(f"sound_{index}_unreadable")
            continue
        if kind not in result:
            result[kind] = {
                **item,
                "path": candidate,
                "sha256": actual,
            }
    return result, issues


def resolve_events(base_dir: Path, short_id: str, timeline: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    library, issues = load_library(base_dir)
    report_path = base_dir / "roteiros" / f"sound_design_{short_id}.json"
    if not report_path.is_file():
        return [], issues
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], issues + ["sound_design_report_invalid"]
    scenes = timeline.get("scenes", []) if isinstance(timeline, dict) else []
    by_number = {i: scene for i, scene in enumerate(scenes, 1) if isinstance(scene, dict)}
    resolved: list[dict[str, Any]] = []
    for item in report.get("events", []) if isinstance(report, dict) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip().lower()
        sound = library.get(kind)
        if not sound:
            continue
        try:
            scene_number = int(item.get("scene"))
        except (TypeError, ValueError):
            continue
        scene = by_number.get(scene_number)
        if not scene:
            continue
        try:
            duration = float(item.get("max_duration", 0.8) or 0.8)
            offset = float(scene.get("start_time", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(duration) or not math.isfinite(offset):
            continue
        duration = max(0.15, min(1.2, duration))
        offset = max(0.0, offset + 0.06)
        try:
            gain_db = float(item.get("gain_db", -19.0) or -19.0)
        except (TypeError, ValueError):
            gain_db = -19.0
        if not math.isfinite(gain_db):
            gain_db = -19.0
        resolved.append({
            "type": kind,
            "path": sound["path"],
            "offset_seconds": offset,
            "duration_seconds": duration,
            "gain_db": max(-30.0, min(-10.0, gain_db)),
            "sha256": sound["sha256"],
            "license": "CC0-1.0",
            "creator": str(sound.get("creator") or ""),
            "source_url": str(sound.get("source_url") or ""),
            "scene_number": scene_number,
        })
    return resolved, issues


__all__ = ["load_library", "resolve_events", "CC0_LICENSES"]
