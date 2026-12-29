#!/usr/bin/env python3
"""ShortAutoPro Render Engine V2.

Acquisition-free renderer boundary:
  frozen local inputs -> render backend -> FFmpeg finalization -> FFprobe -> gates -> atomic commit.

Backends:
  - remotion: Linux/desktop execution with Chromium.
  - ffmpeg: native FFmpeg visual backend for Termux/Android, no browser required.

This module never calls media providers, never creates a new SHORT_ID during
retry/resume, and never publishes a file before output validation succeeds.
"""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from subprocess_guard import run_group
from render_v2.ffmpeg_visual_renderer import render_visual_ffmpeg
from creative_style_profiles import build_scene_overlay, continuous_camera_effect, normalize_creative_style, style_settings
from map_scene_overlay import render_country_map
from optional_visual_processors import process_image_for_render

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).resolve()
RENDER_PROJECT = Path(__file__).resolve().parent / "render_v2"
ENGINE_VERSION = "2.0.2"

def _canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

def _manifest_integrity(payload: dict[str, Any]) -> str:
    unsigned = dict(payload)
    unsigned.pop("integrity_sha256", None)
    return hashlib.sha256(_canonical_json(unsigned)).hexdigest()

def _bounded_env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(low, min(value, high))


FPS = _bounded_env_int("SAP_STUDIO_FPS", 30, 20, 60)
WIDTH = _bounded_env_int("SAP_STUDIO_WIDTH", 1080, 480, 3840)
HEIGHT = _bounded_env_int("SAP_STUDIO_HEIGHT", 1920, 480, 3840)
WIDTH -= WIDTH % 2
HEIGHT -= HEIGHT % 2
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".mkv"}
STATES = ["CREATED","VALIDATING_INPUT","READY","RENDERING","RENDERED","VALIDATING_OUTPUT","PASSED","FAILED","RECOVERY_PENDING","RETRYING","CANCELLED"]

def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")

def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n"); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path); tmp = ""
    finally:
        if tmp:
            try: os.unlink(tmp)
            except OSError: pass

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: root must be object")
    return data

def ass_time(value: str) -> float:
    h, m, rest = value.strip().split(":")
    s, cs = rest.split(".")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 100.0

def validate_ass_contract(path: Path) -> None:
    """Fail early when an ASS file is structurally incompatible with libass."""
    if not path.is_file():
        raise ValueError("SUBTITLE_INVALID: subtitle file missing")
    text = path.read_text(encoding="utf-8", errors="strict")
    sections = {line.strip().lower() for line in text.splitlines() if line.strip().startswith("[") and line.strip().endswith("]")}
    if "[script info]" not in sections:
        raise ValueError("SUBTITLE_INVALID: missing [Script Info]")
    if "[events]" not in sections:
        raise ValueError("SUBTITLE_INVALID: missing [Events]")
    if not ({"[v4+ styles]", "[v4 styles]"} & sections):
        raise ValueError("SUBTITLE_INVALID: missing ASS styles section")
    if not any(line.strip().lower().startswith("dialogue:") for line in text.splitlines()):
        raise ValueError("SUBTITLE_INVALID: no dialogue events")


def parse_ass(path: Path) -> list[dict[str, Any]]:
    validate_ass_contract(path)
    cues = []
    for raw in path.read_text(encoding="utf-8", errors="strict").splitlines():
        if not raw.startswith("Dialogue:"):
            continue
        parts = raw.split(",", 9)
        if len(parts) != 10:
            raise ValueError("SUBTITLE_INVALID: malformed ASS dialogue")
        start, end = ass_time(parts[1]), ass_time(parts[2])
        # Remotion renders subtitle text as React content, not through libass.
        # Strip ASS override blocks before passing the cue to Remotion; the frozen
        # .ass file remains unchanged for the FFmpeg backend.
        text = re.sub(r"\{\\[^}]*\}", "", parts[9])
        text = text.replace(r"\N", "\n").replace(r"\n", "\n").strip()
        if end <= start:
            raise ValueError("SUBTITLE_INVALID: non-positive cue")
        cues.append({"start": start, "end": end, "text": text})
    if any(cues[i]["start"] > cues[i+1]["start"] for i in range(len(cues)-1)):
        raise ValueError("SUBTITLE_INVALID: timestamp regression")
    return cues

def audio_duration(path: Path) -> float:
    p = run_group(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)], capture_output=True, text=True, check=False, timeout=30)
    if p.returncode != 0:
        raise RuntimeError(f"FFPROBE_FAILED:{path.name}")
    value = float((p.stdout or "").strip())
    if not math.isfinite(value) or value <= 0:
        raise RuntimeError("INVALID_DURATION: audio")
    return value

def allocate_scene_durations(
    total_duration: float,
    weights: list[float],
    minimum_scene_seconds: float = 1.15,
) -> list[float]:
    """Allocate the soundtrack across scenes without flicker-fast visual cuts."""
    try:
        total = float(total_duration)
        normalized_weights = [max(0.2, float(value)) for value in weights]
        minimum = max(0.1, float(minimum_scene_seconds))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("INVALID_SCENE_DURATION_INPUT") from exc
    if not math.isfinite(total) or total <= 0 or not normalized_weights:
        raise ValueError("INVALID_SCENE_DURATION_INPUT")
    if any(not math.isfinite(value) for value in normalized_weights):
        raise ValueError("INVALID_SCENE_DURATION_WEIGHT")

    average = total / len(normalized_weights)
    # Keep the floor proportional for unusually dense/short timelines.
    floor = min(minimum, average * 0.70)
    distributable = max(0.0, total - floor * len(normalized_weights))
    weight_total = sum(normalized_weights)
    durations = [
        floor + distributable * weight / weight_total
        for weight in normalized_weights
    ]
    # Absorb floating-point residue so the scene timeline remains audio-locked.
    durations[-1] = max(0.0, total - sum(durations[:-1]))
    return durations


def validate_short_id(short_id: str) -> str:
    sid = str(short_id or "").strip()
    if not sid or not re.fullmatch(r"[A-Za-z0-9._-]+", sid) or ".." in sid:
        raise RuntimeError("RENDER_INPUT_INVALID:short_id")
    return sid

class RenderLock:
    """Exclusive per-Short lock for standalone and pipeline-driven render calls."""

    def __init__(self, short_id: str):
        self.short_id = validate_short_id(short_id)
        self.path = BASE / ".locks" / "renders" / f"{self.short_id}.lock"
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.handle.close()
            self.handle = None
            raise RuntimeError(f"RENDER_LOCK_ACTIVE:{self.short_id}") from exc
        except BaseException:
            self.handle.close()
            self.handle = None
            raise
        try:
            self.handle.seek(0)
            self.handle.truncate()
            self.handle.write(json.dumps({
                "short_id": self.short_id,
                "pid": os.getpid(),
                "started_at": now(),
            }))
            self.handle.flush()
        except BaseException:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None
            raise
        return self

    def __exit__(self, *_):
        if self.handle is not None:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None


def choose_render_id(job_root: Path) -> str:
    if not job_root.exists():
        return "render_001"
    existing = sorted(
        (p.name for p in job_root.iterdir() if p.is_dir() and p.name.startswith("render_")),
        reverse=True,
    )
    if not existing:
        return "render_001"
    # A given SHORT_ID owns one resumable render lineage. Reusing the latest
    # render directory is important: a persisted PASSED state must be revalidated
    # instead of silently creating a fresh render that bypasses stale-state checks.
    return existing[0]

def build_job(short_id: str) -> Path:
    short_id = validate_short_id(short_id)
    requested_style = str(os.getenv("SAP_STUDIO_STYLE", "documentary") or "documentary").strip().lower()
    creative_style = normalize_creative_style(requested_style) or requested_style
    creative_settings = style_settings(creative_style)
    root = BASE / "render_jobs" / short_id
    render_id = choose_render_id(root)
    existing_job = root / render_id
    existing_state = existing_job / "state.json"
    if (
        (existing_job / "job.json").is_file()
        and (existing_job / "manifest.json").is_file()
        and (existing_job / "timeline.json").is_file()
        and existing_state.is_file()
        and read_json(existing_state).get("status") == "PASSED"
    ):
        meta = read_json(existing_job / "job.json")
        if str(meta.get("creative_style", "documentary")) != creative_style:
            raise RuntimeError("RENDER_RESUME_STYLE_MISMATCH: use um novo SHORT_ID para trocar o estilo")
        if meta.get("short_id") != short_id or meta.get("render_id") != render_id:
            raise RuntimeError("RENDER_RESUME_INVALID:passed_identity")
        return existing_job
    source = BASE / "roteiros"
    scene_map_path = source / f"scene_map_{short_id}.json"
    edit_path = source / f"pro_edit_plan_{short_id}.json"
    audio = BASE / "audios" / f"short_{short_id}.mp3"
    ass = BASE / "videos" / f"short_{short_id}.ass"
    media_manifest_path = BASE / "manifests" / f"media_{short_id}.json"
    for p in (scene_map_path, edit_path, audio, media_manifest_path):
        if not p.exists():
            raise RuntimeError(f"RENDER_INPUT_INVALID:{p.name}")
    scenes_raw = read_json(scene_map_path).get("scenes")
    plan = read_json(edit_path)
    media_manifest = read_json(media_manifest_path)
    planned = plan.get("scenes")
    frozen_assets = media_manifest.get("scenes")
    if media_manifest.get("schema_version") != "media-manifest-v2":
        raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_schema")
    expected_integrity = str(media_manifest.get("integrity_sha256") or "")
    if expected_integrity and expected_integrity != _manifest_integrity(media_manifest):
        raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_integrity")
    if media_manifest.get("short_id") != short_id:
        raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_short_id")
    if media_manifest.get("scene_count") != len(frozen_assets or []):
        raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_scene_count")
    media_root = (BASE / "imagens" / ("short_" + short_id)).resolve()
    for idx, row in enumerate(frozen_assets or [], 1):
        if not isinstance(row, dict):
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_scene_%02d" % idx)
        asset = row.get("asset")
        if not isinstance(asset, dict) or asset.get("validated") is not True:
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_asset_%02d" % idx)
        asset_path = Path(str(asset.get("path") or "")).expanduser().resolve()
        try:
            asset_path.relative_to(media_root)
        except ValueError:
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_asset_scope_%02d" % idx)
        expected_scene = scenes_raw[idx - 1] if isinstance(scenes_raw, list) and idx <= len(scenes_raw) else {}
        expected_scene_id = str(
            expected_scene.get("scene_id", expected_scene.get("scene", idx))
        ).strip() if isinstance(expected_scene, dict) else str(idx)
        if (
            int(row.get("scene_number", 0) or 0) != idx
            or str(row.get("scene_id", "") or "").strip() != expected_scene_id
        ):
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_scene_identity_%02d" % idx)
        if not asset_path.is_file() or asset_path.stat().st_size <= 1000:
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_asset_missing_%02d" % idx)
        expected_sha = str(asset.get("checksum_sha256") or "")
        if not expected_sha or sha256(asset_path) != expected_sha:
            raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_asset_checksum_%02d" % idx)
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise RuntimeError("RENDER_INPUT_INVALID:scene_map")
    if not isinstance(planned, list) or len(planned) != len(scenes_raw):
        raise RuntimeError("RENDER_INPUT_INVALID:pro_edit_plan")
    if not isinstance(frozen_assets, list) or len(frozen_assets) != len(scenes_raw):
        raise RuntimeError("RENDER_INPUT_INVALID:media_manifest_scenes")
    duration = audio_duration(audio)
    weights = []
    for scene, edit in zip(scenes_raw, planned):
        words = int(scene.get("words", 0) or 0)
        if words <= 0:
            words = max(1, len(str(scene.get("segment", "")).split()))
        pace = float(edit.get("pace_multiplier", 1.0) or 1.0)
        weights.append(max(0.2, words * max(0.78, min(1.14, pace))))
    durations = allocate_scene_durations(duration, weights)
    root = BASE / "render_jobs" / short_id
    render_id = choose_render_id(root)
    job = root / render_id
    if (job / "job.json").is_file() and (job / "manifest.json").is_file() and (job / "timeline.json").is_file():
        # Resume/retry must preserve the frozen job. If an older V2 job predates
        # the frozen-subtitle contract, repair only that missing derived artifact.
        manifest_path = job / "manifest.json"
        manifest = read_json(manifest_path)
        job_meta = read_json(job / "job.json")
        timeline = read_json(job / "timeline.json")
        if manifest.get("short_id") != short_id:
            raise RuntimeError("RENDER_RESUME_INVALID:manifest_short_id")
        if manifest.get("schema_version") != "render-manifest-v2":
            raise RuntimeError("RENDER_RESUME_INVALID:manifest_schema")
        if job_meta.get("short_id") != short_id:
            raise RuntimeError("RENDER_RESUME_INVALID:job_short_id")
        if timeline.get("short_id") != short_id:
            raise RuntimeError("RENDER_RESUME_INVALID:timeline_short_id")
        if job_meta.get("render_id") != render_id:
            raise RuntimeError("RENDER_RESUME_INVALID:render_id")
        if str(job_meta.get("creative_style", "documentary")) != creative_style:
            raise RuntimeError("RENDER_RESUME_STYLE_MISMATCH: use um novo SHORT_ID para trocar o estilo")
        validate_ass_contract(ass)
        frozen_existing = job / "subtitles" / f"{short_id}.ass"
        if not frozen_existing.is_file():
            frozen_existing.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ass, frozen_existing)
            manifest["subtitles"] = {
                "path": str(frozen_existing),
                "required": True,
                "checksum_sha256": sha256(frozen_existing),
            }
            atomic_json(manifest_path, manifest)
        return job
    public_assets = job / "public" / "assets"
    public_assets.mkdir(parents=True, exist_ok=True)
    derived_assets = job / "derived_assets"
    derived_assets.mkdir(parents=True, exist_ok=True)
    (job / "audio").mkdir(parents=True, exist_ok=True)
    frozen_scenes = []
    t = 0.0
    for idx, (scene, edit, logical) in enumerate(zip(scenes_raw, planned, durations), 1):
        media_row = frozen_assets[idx - 1] if idx - 1 < len(frozen_assets) else {}
        asset = media_row.get("asset", {}) if isinstance(media_row, dict) else {}
        if not isinstance(asset, dict) or asset.get("validated") is not True:
            raise RuntimeError(f"RENDER_ASSET_INVALID:scene_{idx:02d}:manifest_not_validated")
        src = Path(str(asset.get("path") or "")).expanduser().resolve()
        if not src.is_file() or src.stat().st_size <= 1000:
            raise RuntimeError(f"RENDER_ASSET_INVALID:scene_{idx:02d}:manifest_asset_missing")
        if asset.get("checksum_sha256") and sha256(src) != asset.get("checksum_sha256"):
            raise RuntimeError(f"RENDER_ASSET_INVALID:scene_{idx:02d}:manifest_checksum")
        # The renderer never searches for or substitutes media. Placeholders are
        # rejected here as a second independent quality boundary.
        name = src.name.lower()
        if any(token in name for token in ("slate","placeholder","neutral_editorial","editorial_reuse")):
            raise RuntimeError(f"REAL_MEDIA_MISSING:scene_{idx:02d}")
        source_is_video = src.suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}
        render_src = src
        processor_info: dict[str, Any] = {"derived": False, "processors": []}
        if not source_is_video:
            try:
                processor_info = process_image_for_render(
                    src,
                    derived_assets / "processed",
                    creative_style=creative_style,
                    scene=scene,
                )
                candidate = Path(str(processor_info.get("path") or src)).expanduser().resolve()
                if candidate.is_file() and candidate.stat().st_size > 1000:
                    render_src = candidate
            except Exception as exc:
                print(
                    "OPTIONAL_IMAGE_PROCESSOR_SKIPPED "
                    f"scene={idx} error={type(exc).__name__}:{str(exc)[:160]}"
                )
                processor_info = {
                    "derived": False,
                    "processors": [],
                    "warning": f"{type(exc).__name__}:{str(exc)[:180]}",
                }

        rel = f"assets/scene_{idx:02d}{render_src.suffix.lower()}"
        dst = public_assets / f"scene_{idx:02d}{render_src.suffix.lower()}"
        shutil.copy2(render_src, dst)

        emoji_rel = None
        emoji_sha = ""
        lucide_rel = None
        lucide_sha = ""
        overlay = build_scene_overlay(
            creative_style,
            scene.get("segment", ""),
            idx,
            narrative_role=str(scene.get("narrative_role", "")),
            visual_mode=str(scene.get("visual_mode", "")),
        )
        if isinstance(overlay.get("callout"), dict):
            twemoji_code = str(overlay["callout"].get("twemoji_code") or "")
            if twemoji_code:
                twemoji_source = BASE / "assets" / "twemoji" / f"{twemoji_code}.png"
                if twemoji_source.is_file() and twemoji_source.stat().st_size > 80:
                    emoji_rel = f"assets/twemoji_{twemoji_code}.png"
                    emoji_target = public_assets / f"twemoji_{twemoji_code}.png"
                    shutil.copy2(twemoji_source, emoji_target)
                    emoji_sha = sha256(emoji_target)
                    overlay["emoji_asset"] = emoji_rel
                    overlay["emoji_attribution"] = (
                        "Twemoji graphics by Twitter, Inc. and contributors; CC BY 4.0; "
                        "https://creativecommons.org/licenses/by/4.0/"
                    )

        if isinstance(overlay.get("callout"), dict):
            icon_name = str(overlay["callout"].get("icon") or "")
            icon_source = BASE / "assets" / "lucide" / f"{icon_name}.png"
            if icon_name and icon_source.is_file() and icon_source.stat().st_size > 80:
                lucide_rel = f"assets/lucide_{icon_name}.png"
                lucide_target = public_assets / f"lucide_{icon_name}.png"
                shutil.copy2(icon_source, lucide_target)
                lucide_sha = sha256(lucide_target)
                overlay["lucide_asset"] = lucide_rel

        map_info = None
        if os.getenv("SAP_MAP_OVERLAYS", "auto").strip().lower() not in {"0", "false", "off", "none"}:
            map_info = render_country_map(
                scene,
                derived_assets / "maps" / f"map_scene_{idx:02d}.png",
                base_dir=BASE,
            )
        map_rel = None
        map_sha = ""
        if isinstance(map_info, dict):
            map_source = Path(str(map_info.get("path") or ""))
            if map_source.is_file() and map_source.stat().st_size > 1000:
                map_rel = f"assets/map_scene_{idx:02d}.png"
                map_target = public_assets / f"map_scene_{idx:02d}.png"
                shutil.copy2(map_source, map_target)
                map_sha = sha256(map_target)

        effect = {
            "zoom_start": edit.get("zoom_start", 1.0),
            "zoom_end": edit.get("zoom_end", edit.get("zoom_start", 1.0)),
            "pan": edit.get("pan", "center"),
        }
        if creative_style == "one_take":
            effect.update(continuous_camera_effect(t / duration, (t + logical) / duration))
        frozen_scenes.append({
            "scene_id": str(scene.get("scene_id", scene.get("scene", idx))),
            "asset_path": str(src),
            "asset": rel,
            "render_asset_sha256": sha256(dst),
            "derived_asset_sha256": sha256(dst) if processor_info.get("derived") else "",
            "asset_type": "video" if source_is_video else "image",
            "cutout": bool(processor_info.get("cutout", False)),
            "derived_asset": bool(processor_info.get("derived", False)),
            "image_processors": processor_info.get("processors", []),
            "image_processor_warning": processor_info.get("warning"),
            "map_asset": map_rel,
            "map_asset_sha256": map_sha,
            "emoji_asset_sha256": emoji_sha,
            "lucide_asset_sha256": lucide_sha,
            "map_label": str(map_info.get("country", "")) if isinstance(map_info, dict) else "",
            "map_source": str(map_info.get("source", "")) if isinstance(map_info, dict) else "",
            "map_attribution": str(map_info.get("attribution", "")) if isinstance(map_info, dict) else "",
            "duration": round(logical, 6),
            "start_time": round(t, 6),
            "end_time": round(t + logical, 6),
            "source": str(scene.get("source", "")),
            "provenance": scene.get("provenance", {}),
            "validation_status": "FROZEN_LOCAL",
            "checksum_sha256": sha256(src),
            "effect": effect,
            "overlay": overlay,
            "transition": {
                "type": creative_settings["transition"] if creative_settings["transition_duration"] else (edit.get("cut_style", "editorial_cut") if idx > 1 else "none"),
                "duration": creative_settings["transition_duration"] if creative_settings["transition_duration"] else float(edit.get("transition_duration", 0.0) or 0.0),
            },
        })
        t += logical
    asset_credits = []
    for item in frozen_scenes:
        overlay_info = item.get("overlay") if isinstance(item.get("overlay"), dict) else {}
        if overlay_info.get("emoji_asset") and overlay_info.get("emoji_attribution"):
            asset_credits.append(str(overlay_info["emoji_attribution"]))
        if overlay_info.get("lucide_asset"):
            asset_credits.append("Lucide icons by Lucide contributors; ISC license; https://lucide.dev/")
        if item.get("map_asset") and item.get("map_attribution"):
            asset_credits.append(str(item["map_attribution"]) + " https://www.naturalearthdata.com/")

    asset_credits = list(dict.fromkeys(asset_credits))
    credits_text = "\n".join(asset_credits) + ("\n" if asset_credits else "")
    credits_file = job / "asset_credits.txt"
    credits_tmp = credits_file.with_suffix(".txt.tmp")
    credits_tmp.write_text(credits_text, encoding="utf-8")
    os.replace(credits_tmp, credits_file)
    exported_credits = BASE / "manifests" / f"{short_id}_asset_credits.txt"
    exported_credits.parent.mkdir(parents=True, exist_ok=True)
    exported_tmp = exported_credits.with_suffix(".txt.tmp")
    exported_tmp.write_text(credits_text, encoding="utf-8")
    os.replace(exported_tmp, exported_credits)

    frozen_audio = job / "audio" / audio.name
    shutil.copy2(audio, frozen_audio)
    if not ass.is_file():
        raise RuntimeError("SUBTITLE_INVALID:subtitle file missing")
    validate_ass_contract(ass)
    cues = parse_ass(ass)
    subtitle_dir = job / "subtitles"
    subtitle_dir.mkdir(parents=True, exist_ok=True)
    frozen_ass = subtitle_dir / f"{short_id}.ass"
    shutil.copy2(ass, frozen_ass)
    manifest = {
        "schema_version": "render-manifest-v2",
        "short_id": short_id,
        "render_id": render_id,
        "engine_version": ENGINE_VERSION,
        "creative_style": creative_style,
        "frozen_at": now(),
        "assets": frozen_scenes,
        "asset_credits": asset_credits,
        "asset_credits_path": str(credits_file),
        "asset_credits_checksum_sha256": sha256(credits_file),
        "exported_asset_credits_path": str(exported_credits),
        "audio": {"path": str(frozen_audio), "required": True, "checksum_sha256": sha256(frozen_audio)},
        "subtitles": {"path": str(frozen_ass), "required": True, "checksum_sha256": sha256(frozen_ass)},
    }
    timeline = {
        "schema_version": "render-timeline-v2",
        "short_id": short_id,
        "render_id": render_id,
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "duration": round(duration, 6),
        "creative_style": creative_style,
        "transition": creative_settings["transition"],
        "transition_duration": float(creative_settings["transition_duration"]),
        "scenes": frozen_scenes,
        "subtitles": cues,
    }
    job_json = {
        "schema_version": "render-job-v2",
        "job_id": f"{short_id}:{render_id}",
        "short_id": short_id,
        "render_id": render_id,
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "duration_target": round(duration, 6),
        "orientation": "portrait" if HEIGHT > WIDTH else "landscape",
        "codec": "h264",
        "audio_required": True,
        "subtitles_required": True,
        "created_at": now(),
        "engine_version": ENGINE_VERSION,
        "creative_style": creative_style,
        "asset_credits_path": str(credits_file),
    }
    atomic_json(job/"job.json", job_json)
    atomic_json(job/"manifest.json", manifest)
    atomic_json(job/"timeline.json", timeline)
    atomic_json(job/"state.json", {"job_id": job_json["job_id"], "status":"CREATED","history":[{"status":"CREATED","at":now()}]})
    return job

def transition(job: Path, status: str, **extra: Any) -> None:
    if status not in STATES:
        raise ValueError(status)
    path = job / "state.json"
    state = read_json(path) if path.is_file() else {"job_id": job.name, "history":[]}
    current = str(state.get("status", "CREATED"))
    allowed = {
        "CREATED":{"VALIDATING_INPUT","CANCELLED"},
        "VALIDATING_INPUT":{"READY","FAILED"},
        "READY":{"RENDERING","FAILED"},
        "RENDERING":{"RENDERED","FAILED"},
        "RENDERED":{"VALIDATING_OUTPUT","FAILED"},
        "VALIDATING_OUTPUT":{"PASSED","FAILED"},
        "FAILED":{"RECOVERY_PENDING","RETRYING","CANCELLED"},
        "RECOVERY_PENDING":{"RETRYING","CANCELLED"},
        "RETRYING":{"VALIDATING_INPUT","RENDERING","FAILED"},
        "PASSED":{"FAILED"},
        "CANCELLED":set(),
    }
    if status != current and status not in allowed.get(current, set()):
        raise RuntimeError(f"INVALID_STATE_TRANSITION:{current}->{status}")
    state.update(extra)
    state["status"] = status
    state.setdefault("history", []).append({"status":status,"at":now(),**extra})
    atomic_json(path,state)

_INTERRUPTIBLE_RENDER_STATES = {
    "VALIDATING_INPUT",
    "READY",
    "RENDERING",
    "RENDERED",
    "VALIDATING_OUTPUT",
}


def prepare_render_attempt(job: Path) -> dict[str, Any]:
    """Move a failed or interrupted render back through a validated retry path."""
    state_path = job / "state.json"
    state = read_json(state_path) if state_path.is_file() else {"status": "CREATED"}
    status = str(state.get("status", "CREATED") or "CREATED").upper()

    # The OS render lock guarantees a second caller reaches this function only
    # after the previous renderer has exited. An in-progress state therefore
    # represents an interrupted attempt, not a live render to overwrite.
    if status in _INTERRUPTIBLE_RENDER_STATES:
        transition(
            job,
            "FAILED",
            error_code="RENDER_INTERRUPTED",
            interrupted_state=status,
        )
        status = "FAILED"

    if status == "FAILED":
        transition(job, "RECOVERY_PENDING", recovery_reason="retry_requested")
        status = "RECOVERY_PENDING"

    if status == "RECOVERY_PENDING":
        transition(job, "RETRYING", retry_started_at=now())
        status = "RETRYING"

    if status not in {"CREATED", "RETRYING"}:
        raise RuntimeError(f"RENDER_RESUME_INVALID:state:{status}")

    transition(
        job,
        "VALIDATING_INPUT",
        attempt_started_at=now(),
        error_code=None,
        error=None,
    )
    return read_json(state_path)


def run_cmd(cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return run_group(cmd, cwd=cwd, capture_output=True, text=True, check=False, timeout=timeout)

def validate_input(job: Path) -> dict[str, Any]:
    job_meta = read_json(job/"job.json")
    manifest = read_json(job/"manifest.json")
    timeline = read_json(job/"timeline.json")
    expected_short_id = validate_short_id(str(job_meta.get("short_id") or ""))
    expected_root = (BASE / "render_jobs" / expected_short_id).resolve()
    try:
        job.resolve().relative_to(expected_root)
    except ValueError:
        raise RuntimeError("RENDER_INPUT_INVALID:job_scope")
    if manifest.get("short_id") != expected_short_id:
        raise RuntimeError("RENDER_INPUT_INVALID:manifest_short_id")
    if timeline.get("short_id") != expected_short_id:
        raise RuntimeError("RENDER_INPUT_INVALID:timeline_short_id")
    errors=[]
    assets=manifest.get("assets",[])
    if not assets: errors.append("RENDER_ASSET_MISSING")
    for item in assets:
        if not isinstance(item, dict):
            errors.append("RENDER_ASSET_INVALID:row")
            continue
        path=Path(str(item.get("asset_path","")))
        if not path.is_file() or path.stat().st_size <= 1000:
            errors.append(f"RENDER_ASSET_MISSING:{item.get('scene_id')}")
            continue
        if item.get("validation_status")!="FROZEN_LOCAL":
            errors.append(f"RENDER_ASSET_INVALID:{item.get('scene_id')}")
        expected_sha=str(item.get("checksum_sha256") or "")
        if not expected_sha or sha256(path)!=expected_sha:
            errors.append(f"RENDER_ASSET_CHECKSUM:{item.get('scene_id')}")

        public_root = (job / "public").resolve()
        for field, checksum_field, error_name in (
            ("asset", "render_asset_sha256", "RENDER_DERIVED_ASSET"),
            ("map_asset", "map_asset_sha256", "RENDER_MAP_ASSET"),
        ):
            rel = str(item.get(field) or "").strip()
            if not rel:
                continue
            candidate = (public_root / rel).resolve()
            try:
                candidate.relative_to(public_root)
            except ValueError:
                errors.append(f"{error_name}_SCOPE:{item.get('scene_id')}")
                continue
            if not candidate.is_file() or candidate.stat().st_size <= 80:
                errors.append(f"{error_name}_MISSING:{item.get('scene_id')}")
                continue
            expected_derived = str(item.get(checksum_field) or "")
            if expected_derived and sha256(candidate) != expected_derived:
                errors.append(f"{error_name}_CHECKSUM:{item.get('scene_id')}")

        overlay = item.get("overlay") if isinstance(item.get("overlay"), dict) else {}
        emoji_rel = str(overlay.get("emoji_asset") or "").strip()
        if emoji_rel:
            emoji_path = (public_root / emoji_rel).resolve()
            try:
                emoji_path.relative_to(public_root)
            except ValueError:
                errors.append(f"RENDER_EMOJI_ASSET_SCOPE:{item.get('scene_id')}")
            else:
                if not emoji_path.is_file() or emoji_path.stat().st_size <= 80:
                    errors.append(f"RENDER_EMOJI_ASSET_MISSING:{item.get('scene_id')}")
                else:
                    expected_emoji = str(item.get("emoji_asset_sha256") or "")
                    if expected_emoji and sha256(emoji_path) != expected_emoji:
                        errors.append(f"RENDER_EMOJI_ASSET_CHECKSUM:{item.get('scene_id')}")

        lucide_rel = str(overlay.get("lucide_asset") or "").strip()
        if lucide_rel:
            lucide_path = (public_root / lucide_rel).resolve()
            try:
                lucide_path.relative_to(public_root)
            except ValueError:
                errors.append(f"RENDER_LUCIDE_ASSET_SCOPE:{item.get('scene_id')}")
            else:
                if not lucide_path.is_file() or lucide_path.stat().st_size <= 80:
                    errors.append(f"RENDER_LUCIDE_ASSET_MISSING:{item.get('scene_id')}")
                else:
                    expected_lucide = str(item.get("lucide_asset_sha256") or "")
                    if expected_lucide and sha256(lucide_path) != expected_lucide:
                        errors.append(f"RENDER_LUCIDE_ASSET_CHECKSUM:{item.get('scene_id')}")
    audio=Path(str(manifest.get("audio",{}).get("path","")))
    if not audio.is_file(): errors.append("AUDIO_STREAM_MISSING")
    else:
        expected_audio=str(manifest.get("audio",{}).get("checksum_sha256") or "")
        if not expected_audio or sha256(audio)!=expected_audio:
            errors.append("AUDIO_CHECKSUM_INVALID")
    subtitle=Path(str(manifest.get("subtitles",{}).get("path","")))
    if not subtitle.is_file():
        errors.append("SUBTITLE_INVALID:frozen_ass_missing")
    else:
        expected_subtitle=str(manifest.get("subtitles",{}).get("checksum_sha256") or "")
        if not expected_subtitle or sha256(subtitle)!=expected_subtitle:
            errors.append("SUBTITLE_CHECKSUM_INVALID")
        try:
            validate_ass_contract(subtitle)
            parse_ass(subtitle)
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append(str(exc))
    if timeline.get("short_id") != manifest.get("short_id"): errors.append("RENDER_INPUT_INVALID:identity")
    if len(timeline.get("scenes",[])) != len(assets): errors.append("RENDER_INPUT_INVALID:timeline")
    if errors: raise RuntimeError(";".join(errors))
    return {"asset_count":len(assets),"subtitle_count":len(timeline.get("subtitles",[]))}

def remotion_binary() -> Path:
    p=RENDER_PROJECT/"node_modules"/".bin"/("remotion.cmd" if os.name=="nt" else "remotion")
    if p.is_file(): return p
    raise RuntimeError("RENDER_RUNTIME_MISSING:render_v2/node_modules; install render_v2 dependencies first")

def is_termux_android() -> bool:
    return Path("/data/data/com.termux/files/usr").is_dir() or bool(os.getenv("TERMUX_VERSION"))


def render_backend() -> str:
    requested = os.getenv("SAP_RENDER_V2_BACKEND", "auto").strip().lower() or "auto"
    if requested == "hyperframes":
        raise RuntimeError("RENDER_BACKEND_EXPERIMENTAL_DISABLED: HyperFrames ainda não passou pela validação de projeto e sincronização")
    if requested not in {"auto", "remotion", "ffmpeg"}:
        raise RuntimeError(f"RENDER_BACKEND_INVALID:{requested}")
    if requested == "ffmpeg":
        return "ffmpeg"
    if requested == "remotion":
        if is_termux_android():
            raise RuntimeError("RENDER_RUNTIME_UNSUPPORTED:remotion_android_requires_browser")
        return "remotion"
    return "ffmpeg" if is_termux_android() else "remotion"


def render_visual_remotion(job: Path) -> Path:
    output=job/"rendered.visual.mp4"
    output.unlink(missing_ok=True)
    props=job/"remotion_props.json"
    timeline=read_json(job/"timeline.json")
    props_data={"fps":FPS,"width":WIDTH,"height":HEIGHT,"duration_target":timeline["duration"],"timeline":timeline}
    atomic_json(props,props_data)
    cmd=[str(remotion_binary()),"render",str(RENDER_PROJECT/"src/index.tsx"),"ShortAutoProV2",str(output),
         "--props",str(props),"--public-dir",str(job/"public"),"--width",str(WIDTH),"--height",str(HEIGHT),"--fps",str(FPS),
         "--pixel-format","yuv420p","--codec","h264","--crf",os.getenv("SAP_RENDER_V2_CRF","20"),
         "--concurrency",os.getenv("SAP_RENDER_V2_CONCURRENCY","2"),"--log","error"]
    timeout=int(os.getenv("SAP_RENDER_V2_TIMEOUT_SECONDS","1800"))
    p=run_cmd(cmd,BASE,timeout)
    if p.returncode!=0:
        raise RuntimeError(f"REMOTION_FAILED:{p.returncode}:{(p.stderr or '')[-1600:]}")
    if not output.is_file() or output.stat().st_size<=1000:
        raise RuntimeError("REMOTION_FAILED:empty_output")
    return output


def _resolve_color_lut() -> Path | None:
    requested = os.getenv("SAP_COLOR_LUT", "cinematic_soft").strip()
    if not requested or requested.lower() in {"none", "off", "0", "false"}:
        return None
    path = Path(requested).expanduser()
    if not path.is_absolute():
        if path.suffix.lower() != ".cube":
            path = path.with_suffix(".cube")
        candidates = [
            BASE / "assets" / "luts" / path.name,
            Path(__file__).resolve().parent / "assets" / "luts" / path.name,
        ]
        path = next((candidate for candidate in candidates if candidate.is_file()), candidates[0])
    path = path.resolve()
    if path.suffix.lower() != ".cube" or not path.is_file():
        raise RuntimeError(f"COLOR_LUT_MISSING:{path}")
    if path.stat().st_size > 2 * 1024 * 1024:
        raise RuntimeError("COLOR_LUT_TOO_LARGE")
    return path


def _apply_lut_to_remotion_visual(path: Path) -> Path:
    """Apply the same small 3D LUT to desktop Remotion output."""
    lut = _resolve_color_lut()
    if lut is None:
        return path
    temp = path.with_name("rendered.visual.lut.mp4")
    temp.unlink(missing_ok=True)
    escaped = str(lut).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-vf", f"lut3d=file='{escaped}':interp=tetrahedral",
        "-an", "-c:v", "libx264",
        "-preset", os.getenv("SAP_RENDER_V2_PRESET", "veryfast"),
        "-crf", os.getenv("SAP_RENDER_V2_CRF", "20"),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temp),
    ]
    proc = run_cmd(command, BASE, int(os.getenv("SAP_RENDER_V2_FFMPEG_TIMEOUT_SECONDS", "1200")))
    if proc.returncode != 0 or not temp.is_file() or temp.stat().st_size <= 1000:
        raise RuntimeError(f"COLOR_LUT_APPLY_FAILED:{(proc.stderr or '')[-1000:]}")
    os.replace(temp, path)
    return path


def render_visual(job: Path) -> tuple[Path, str]:
    backend = render_backend()
    if backend == "ffmpeg":
        return render_visual_ffmpeg(job, cwd=BASE), backend
    visual = render_visual_remotion(job)
    return _apply_lut_to_remotion_visual(visual), backend


def ffmpeg_finalize(job: Path) -> Path:
    visual = job / "rendered.visual.mp4"
    audio = Path(str(read_json(job / "manifest.json")["audio"]["path"]))
    temp = job / "final.rendering.mp4"
    temp.unlink(missing_ok=True)
    timeline = read_json(job / "timeline.json")
    from cc0_sfx_library import resolve_events

    sfx_events, sfx_issues = resolve_events(BASE, job.parent.name, timeline)
    valid_events = [
        event for event in sfx_events
        if isinstance(event.get("path"), Path) and event["path"].is_file()
    ]
    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(visual), "-i", str(audio),
    ]
    for event in valid_events:
        command.extend(["-i", str(event["path"])])

    if valid_events:
        graph = [
            "[1:a]aresample=48000,asetpts=PTS-STARTPTS[sap_voice]"
        ]
        mix_labels = ["[sap_voice]"]
        for index, event in enumerate(valid_events):
            input_index = index + 2
            duration = max(0.15, min(1.2, float(event["duration_seconds"])))
            offset = max(0.0, float(event["offset_seconds"]))
            gain = max(-30.0, min(-10.0, float(event["gain_db"])))
            delay_ms = max(0, round(offset * 1000))
            fade_duration = min(0.14, duration)
            fade_start = max(0.0, duration - fade_duration)
            label = f"sap_sfx_{index}"
            graph.append(
                f"[{input_index}:a]aresample=48000,asetpts=PTS-STARTPTS,"
                f"atrim=duration={duration:.3f},volume={gain:.1f}dB,"
                f"afade=t=out:st={fade_start:.3f}:d={fade_duration:.3f},"
                f"adelay={delay_ms}|{delay_ms}[{label}]"
            )
            mix_labels.append(f"[{label}]")
        graph.append(
            "".join(mix_labels)
            + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0[sap_audio_mix]"
        )
        command.extend([
            "-filter_complex", ";".join(graph),
            "-map", "0:v:0", "-map", "[sap_audio_mix]", "-ac", "2",
        ])
    else:
        command.extend(["-map", "0:v:0", "-map", "1:a:0"])

    command.extend([
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", "-movflags", "+faststart", str(temp),
    ])
    proc = run_cmd(command, BASE, int(os.getenv("SAP_RENDER_V2_FFMPEG_TIMEOUT_SECONDS", "1200")))
    if proc.returncode != 0:
        raise RuntimeError(f"FFMPEG_FAILED:{proc.returncode}:{(proc.stderr or '')[-1600:]}")
    if not temp.is_file() or temp.stat().st_size <= 1000:
        raise RuntimeError("FFMPEG_FAILED:empty_output")

    sfx_report = {
        "short_id": job.parent.name,
        "status": "APPLIED" if valid_events else "NO_CC0_ASSETS",
        "count": len(valid_events),
        "events": [
            {
                "type": event.get("type"),
                "scene": event.get("scene_number"),
                "license": event.get("license"),
                "creator": event.get("creator"),
                "source_url": event.get("source_url"),
                "sha256": event.get("sha256"),
            }
            for event in valid_events
        ],
        "issues": sfx_issues,
    }
    try:
        atomic_json(BASE / "reports" / "evolution" / f"sfx_mix_{job.parent.name}.json", sfx_report)
    except Exception:
        pass
    return temp

def validate_output(path: Path, job: Path) -> dict[str, Any]:
    report=ffprobe_validator(path, job)
    if not report["quality_gate"]: raise RuntimeError("QUALITY_GATE_FAIL:"+",".join(report["errors"]))
    return report

def ffprobe_validator(path: Path, job: Path) -> dict[str, Any]:
    errors=[]
    if not path.is_file() or path.stat().st_size <= 1000: errors.append("MP4_EXISTS_OR_SIZE")
    probe=run_cmd(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)],BASE,45)
    if probe.returncode!=0: errors.append("FFPROBE_FAILED")
    try: data=json.loads(probe.stdout or "{}")
    except Exception: data={}; errors.append("FFPROBE_JSON_INVALID")
    streams=data.get("streams",[]) if isinstance(data,dict) else []
    fmt=data.get("format",{}) if isinstance(data,dict) else {}
    video=next((s for s in streams if s.get("codec_type")=="video"),{})
    audio=next((s for s in streams if s.get("codec_type")=="audio"),{})
    target=float(read_json(job/"job.json")["duration_target"])
    try: actual=float(fmt.get("duration",0))
    except Exception: actual=0
    if not video: errors.append("VIDEO_STREAM_MISSING")
    if not audio: errors.append("AUDIO_STREAM_MISSING")
    if video and (int(video.get("width",0)),int(video.get("height",0)))!=(WIDTH,HEIGHT): errors.append("INVALID_RESOLUTION")
    if video and video.get("codec_name")!="h264": errors.append("INVALID_VIDEO_CODEC")
    if audio and audio.get("codec_name")!="aac": errors.append("INVALID_AUDIO_CODEC")
    if not math.isfinite(actual) or actual<=0 or abs(actual-target)>max(0.45,target*0.02): errors.append("INVALID_DURATION")
    if video:
        rate = str(video.get("avg_frame_rate", ""))
        try:
            numerator, denominator = rate.split("/", 1)
            actual_fps = float(numerator) / max(0.0001, float(denominator))
        except (TypeError, ValueError, ZeroDivisionError):
            actual_fps = 0.0
        if abs(actual_fps - FPS) > 0.15:
            errors.append("INVALID_FPS")
    decode_timeout = max(60, min(21600, int(target * 2 + 300)))
    decode=run_cmd(["ffmpeg","-v","error","-xerror","-i",str(path),"-map","0:v:0","-map","0:a:0","-f","null","-"],BASE,decode_timeout)
    if decode.returncode!=0: errors.append("OUTPUT_DECODE_FAILED")
    first=run_cmd(["ffmpeg","-v","error","-i",str(path),"-vf",r"select=eq(n\,0),signalstats,metadata=print:file=-","-frames:v","1","-f","null","-"],BASE,45)
    first_text=(first.stdout or "")+(first.stderr or "")
    yavg=None
    for line in first_text.splitlines():
        if "YAVG=" in line:
            try: yavg=float(line.split("YAVG=",1)[1].split()[0].strip("\r"))
            except Exception: pass
    if first.returncode!=0 or yavg is None: errors.append("FIRST_FRAME_INVALID")
    elif yavg < 3.0: errors.append("FIRST_FRAME_BLACK")
    black=run_cmd(["ffmpeg","-v","info","-i",str(path),"-vf","blackdetect=d=0.75:pix_th=0.01","-an","-f","null","-"],BASE,max(60,min(300,int(target*3+30))))
    black_text=(black.stderr or "")+(black.stdout or "")
    if "black_start:0" in black_text and "black_duration:" in black_text:
        import re
        m=re.search(r"black_start:0[^\n]*black_duration:([0-9.]+)",black_text)
        if m and float(m.group(1))>=0.75: errors.append("FATAL_OPENING_BLACK_SEGMENT")
    audio_silence=run_cmd(["ffmpeg","-v","info","-i",str(path),"-map","0:a:0","-af","silencedetect=n=-55dB:d=1.5","-f","null","-"],BASE,max(60,min(300,int(target*3+30))))
    silence_text=(audio_silence.stderr or "")+(audio_silence.stdout or "")
    if "silence_start: 0" in silence_text and "silence_duration:" in silence_text:
        errors.append("AUDIO_COMPLETELY_SILENT_AT_START")
    report={
        "engine":"render_v2","version":ENGINE_VERSION,"short_id":read_json(job/"job.json")["short_id"],"render_id":read_json(job/"job.json")["render_id"],
        "backend": read_json(job/"state.json").get("backend", "unknown") if (job/"state.json").is_file() else "unknown",
        "status":"PASSED" if not errors else "FAILED","duration_seconds":actual,"video_stream":bool(video),"audio_stream":bool(audio),
        "real_media":all(x.get("validation_status")=="FROZEN_LOCAL" for x in read_json(job/"manifest.json").get("assets",[])),
        "first_frame_valid":not any(x in errors for x in ("FIRST_FRAME_INVALID","FIRST_FRAME_BLACK")),
        "ffprobe":"PASS" if not any(x.startswith("FFPROBE") for x in errors) else "FAIL",
        "quality_gate":"PASS" if not errors else "FAIL","errors":errors,
    }
    atomic_json(job/"render_report.json",report)
    return report

def commit_output(temp: Path, job: Path, short_id: str) -> Path:
    final=BASE/"videos"/f"short_v6_{short_id}.mp4"
    final.parent.mkdir(parents=True,exist_ok=True)
    staging=job/"final.commit.mp4"
    source_size=temp.stat().st_size
    if source_size <= 0:
        raise RuntimeError("ATOMIC_COMMIT_FAILED:source_empty")
    try:
        with temp.open("rb") as src, staging.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024*1024)
            dst.flush()
            os.fsync(dst.fileno())
        copied_size=staging.stat().st_size
        if copied_size != source_size:
            raise RuntimeError(f"ATOMIC_COMMIT_FAILED:size_mismatch:{source_size}:{copied_size}")
        os.replace(staging, final)
        return final
    finally:
        staging.unlink(missing_ok=True)

def write_render_identity(short_id: str, job: Path, final_video: Path) -> Path:
    """Bind the validated render to the canonical topic and frozen render inputs."""
    topic_path = BASE / "roteiros" / f"used_topic_{short_id}.txt"
    if not topic_path.is_file():
        topic_path = BASE / "roteiros" / f"topic_{short_id}.txt"
    try:
        topic = topic_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(f"RENDER_IDENTITY_TOPIC_MISSING:{topic_path}") from exc
    if not topic:
        raise RuntimeError("RENDER_IDENTITY_TOPIC_EMPTY")
    manifest_path = job / "manifest.json"
    timeline_path = job / "timeline.json"
    report_path = job / "render_report.json"
    if not final_video.is_file() or not report_path.is_file():
        raise RuntimeError("RENDER_IDENTITY_RENDER_EVIDENCE_MISSING")
    report = read_json(report_path)
    if report.get("status") != "PASSED" or report.get("short_id") != short_id:
        raise RuntimeError("RENDER_IDENTITY_RENDER_REPORT_MISMATCH")
    job_meta = read_json(job / "job.json")
    if job_meta.get("short_id") != short_id:
        raise RuntimeError("RENDER_IDENTITY_JOB_MISMATCH")
    payload = {
        "schema": "SHORTAUTOPRO_RENDER_IDENTITY_V1",
        "short_id": short_id,
        "topic": topic,
        "topic_sha256": hashlib.sha256(topic.encode("utf-8")).hexdigest(),
        "render_id": str(job_meta.get("render_id") or ""),
        "final_video_sha256": sha256(final_video),
        "render_manifest_sha256": sha256(manifest_path),
        "render_timeline_sha256": sha256(timeline_path),
        "render_report_sha256": sha256(report_path),
        "created_at": now(),
    }
    if not payload["render_id"]:
        raise RuntimeError("RENDER_IDENTITY_RENDER_ID_MISSING")
    destination = BASE / "manifests" / f"{short_id}_render_identity.json"
    atomic_json(destination, payload)
    print(f"RENDER_IDENTITY=PASS short_id={short_id} render_id={payload['render_id']}")
    return destination


def _render_locked(sid: str) -> int:
    try:
        job=build_job(sid)
        state=read_json(job/"state.json") if (job/"state.json").is_file() else {"status":"CREATED"}
        if state.get("status")=="PASSED":
            report_path = job/"render_report.json"
            final_path = BASE/"videos"/f"short_v6_{sid}.mp4"
            if not report_path.is_file() or not final_path.is_file():
                transition(job,"FAILED",error_code="PASSED_STATE_INVALID",error="missing_passed_artifact")
                raise RuntimeError("PASSED_STATE_INVALID:missing_artifact")
            report=read_json(report_path)
            job_meta=read_json(job/"job.json")
            if report.get("status")!="PASSED" or report.get("short_id")!=sid or job_meta.get("short_id")!=sid:
                transition(job,"FAILED",error_code="PASSED_STATE_INVALID",error="identity_or_report")
                raise RuntimeError("PASSED_STATE_INVALID:identity_or_report")
            verified=validate_output(final_path,job)
            if verified.get("status")!="PASSED" or verified.get("short_id")!=sid:
                transition(job,"FAILED",error_code="PASSED_STATE_INVALID",error="final_revalidation")
                raise RuntimeError("PASSED_STATE_INVALID:final_revalidation")
            write_render_identity(sid, job, final_path)
            print(json.dumps(verified,ensure_ascii=False)); return 0
        prepare_render_attempt(job)
        detail=validate_input(job)
        transition(job,"READY",input=detail)
        transition(job,"RENDERING")
        started=time.monotonic()
        visual, backend=render_visual(job)
        transition(job,"RENDERED",render_seconds=round(time.monotonic()-started,3),backend=backend)
        transition(job,"VALIDATING_OUTPUT")
        temp=ffmpeg_finalize(job)
        report=validate_output(temp,job)
        if not report["quality_gate"]:
            transition(job,"FAILED",error_code="QUALITY_GATE_FAIL",errors=report["errors"])
            return 1
        final=commit_output(temp,job,sid)
        write_render_identity(sid, job, final)
        transition(job,"PASSED",output=str(final),report=report)
        print(json.dumps(report,ensure_ascii=False))
        return 0
    except subprocess.TimeoutExpired as exc:
        try: transition(job,"FAILED",error_code="RENDER_TIMEOUT")
        except Exception: pass
        print("RENDER_TIMEOUT",exc); return 1
    except Exception as exc:
        try:
            if 'job' in locals():
                transition(job,"FAILED",error_code=str(exc).split(":",1)[0],error=str(exc)[-2000:])
        except Exception: pass
        print(f"RENDER_ENGINE_V2_FAILED: {exc}"); return 1


def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--short-id",required=True)
    args=parser.parse_args()
    try:
        sid = validate_short_id(args.short_id)
    except RuntimeError as exc:
        print(str(exc))
        return 2
    try:
        with RenderLock(sid):
            return _render_locked(sid)
    except RuntimeError as exc:
        if str(exc).startswith("RENDER_LOCK_ACTIVE:"):
            print(str(exc))
            return 2
        print(f"RENDER_ENGINE_V2_FAILED: {exc}")
        return 1
    except OSError as exc:
        print(f"RENDER_LOCK_ERROR: {exc}")
        return 1


if __name__=="__main__":
    raise SystemExit(main())
