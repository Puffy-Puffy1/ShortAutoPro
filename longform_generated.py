"""Safe opt-in bridge from immutable local long-form manifests to chapter rendering."""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any, Callable

from generative_video_poc.manifest import verify_ready_manifest


def load_longform_generated_manifest(path: str | Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate manifest identity, schedule, media hashes and 16:9 FFprobe metadata."""
    manifest_path = Path(path).expanduser().resolve()
    raw = manifest_path.read_bytes()
    payload = verify_ready_manifest(manifest_path)
    if manifest_path.read_bytes() != raw:
        raise ValueError("generated manifest changed while being validated")
    project = payload.get("project")
    if not isinstance(project, dict) or project.get("kind") != "longform":
        raise ValueError("generated manifest must be a longform project")
    if project.get("aspect_ratio") != "16:9":
        raise ValueError("longform generated clips must use 16:9")
    try:
        target = int(project["target_duration_seconds"])
        clip_seconds = int(project["clip_seconds"])
        width = int(project["width"])
        height = int(project["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("longform manifest project metadata is invalid") from exc
    if target <= 0 or target > 7200 or clip_seconds <= 0 or width <= height or height <= 0:
        raise ValueError("longform manifest dimensions or duration are invalid")
    if abs((width / height) - (16 / 9)) > 0.03:
        raise ValueError("longform manifest dimensions do not match 16:9")

    clips = payload.get("clips")
    expected_count = math.ceil(target / clip_seconds)
    if not isinstance(clips, list) or len(clips) != expected_count or payload.get("clip_count") != expected_count:
        raise ValueError("longform manifest clip count does not cover the declared timeline")

    cursor = 0
    for expected_index, clip in enumerate(clips, start=1):
        if not isinstance(clip, dict):
            raise ValueError("longform manifest contains an invalid clip row")
        try:
            index = int(clip["clip_index"])
            start = int(clip["start_seconds"])
            duration = int(clip["duration_seconds"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("longform manifest clip timing is invalid") from exc
        expected_duration = min(clip_seconds, target - cursor)
        if index != expected_index or start != cursor or duration != expected_duration:
            raise ValueError("longform manifest timeline is not contiguous and ordered")
        if not str(clip.get("prompt") or "").strip():
            raise ValueError(f"clip {index} has no recorded generation prompt")
        probe = clip.get("ffprobe")
        if not isinstance(probe, dict) or probe.get("status") != "GENERATED_AND_PROBED":
            raise ValueError(f"clip {index} has no successful FFprobe record")
        try:
            probe_duration = float(probe.get("duration_seconds") or 0)
            probe_width = int(probe.get("width") or 0)
            probe_height = int(probe.get("height") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"clip {index} FFprobe metadata is invalid") from exc
        if not math.isfinite(probe_duration) or probe_duration <= 0:
            raise ValueError(f"clip {index} duration is invalid")
        if abs(probe_duration - duration) > max(1.25, duration * 0.12):
            raise ValueError(f"clip {index} duration differs from its scheduled interval")
        if probe_width <= probe_height or probe_height <= 0 or abs((probe_width / probe_height) - (16 / 9)) > 0.03:
            raise ValueError(f"clip {index} is not a landscape 16:9 video")
        if not str(probe.get("video_codec") or "").strip():
            raise ValueError(f"clip {index} has no video codec metadata")
        cursor += duration
    if cursor != target:
        raise ValueError("longform manifest does not cover its declared duration")

    spec_sha = hashlib.sha256(
        json.dumps(project, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    identity = {
        "manifest_path": str(manifest_path),
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "integrity_sha256": str(payload.get("integrity_sha256") or ""),
        "project_id": str(payload.get("project_id") or ""),
        "spec_sha256": spec_sha,
        "target_duration_seconds": target,
        "clip_count": len(clips),
    }
    return payload, identity


def prepare_chapter_clip_segments(
    manifest: dict[str, Any],
    visual_contract: dict[str, Any],
    timeline_start: float,
    chapter_duration: float,
    chapter_dir: Path,
    verify_scene_pixels: Callable[..., dict[str, Any]],
) -> tuple[list[Path], list[dict[str, Any]]]:
    """Verify every source clip used by this chapter and cut its exact timeline overlap."""
    intent = str(visual_contract.get("scene_intent") or "").strip()
    must = visual_contract.get("must")
    avoid = visual_contract.get("avoid")
    if not intent or not isinstance(must, list) or not must or not isinstance(avoid, list):
        raise ValueError("chapter visual contract is incomplete")
    timeline_end = timeline_start + chapter_duration
    segment_dir = chapter_dir / "generated_clips"
    segment_dir.mkdir(parents=True, exist_ok=True)
    segments: list[Path] = []
    evidence: list[dict[str, Any]] = []
    covered = 0.0

    for clip in manifest["clips"]:
        clip_start = float(clip["start_seconds"])
        clip_duration = float(clip["duration_seconds"])
        clip_end = clip_start + clip_duration
        overlap_start = max(timeline_start, clip_start)
        overlap_end = min(timeline_end, clip_end)
        overlap_duration = overlap_end - overlap_start
        if overlap_duration <= 0.001:
            continue

        source = Path(str(clip["path"])).expanduser().resolve()
        verification = verify_scene_pixels(
            source, must, avoid, intent, {"tipo": "video", "clip_index": clip["clip_index"]}
        )
        if not isinstance(verification, dict) or verification.get("status") != "PASS":
            reason = verification.get("reason", "visual_verification_uncertain") if isinstance(verification, dict) else "invalid_verification_result"
            raise RuntimeError(
                f"generated_clip_visual_qa_failed: chapter={chapter_dir.name} "
                f"clip={clip['clip_index']} reason={reason}"
            )

        offset = overlap_start - clip_start
        segment = segment_dir / (
            f"clip_{int(clip['clip_index']):05d}_from_{offset:.3f}_"
            f"duration_{overlap_duration:.3f}.mp4"
        )
        subprocess.run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{offset:.3f}", "-i", str(source),
            "-t", f"{overlap_duration:.3f}", "-an",
            "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-pix_fmt", "yuv420p", "-r", "30", str(segment),
        ], check=True, timeout=480)
        if not segment.is_file() or segment.stat().st_size <= 1000:
            raise RuntimeError(f"generated_clip_segment_invalid: clip={clip['clip_index']}")
        segments.append(segment)
        covered += overlap_duration
        evidence.append({
            "clip_index": int(clip["clip_index"]),
            "source_sha256": str(clip["sha256"]),
            "source_start_seconds": clip_start,
            "chapter_overlap_start_seconds": round(overlap_start, 3),
            "chapter_overlap_duration_seconds": round(overlap_duration, 3),
            "verification": verification,
        })

    if not segments or covered < chapter_duration - 0.08:
        raise RuntimeError(
            f"generated_clip_timeline_gap: chapter={chapter_dir.name} "
            f"covered={covered:.3f}s required={chapter_duration:.3f}s"
        )
    return segments, evidence


def render_generated_chapter(
    chapter_dir: Path,
    segments: list[Path],
    audio: Path,
    duration: float,
    ass: Path,
    ass_filter: Callable[[Path], str],
) -> Path:
    """Render verified generated segments with the existing chapter audio/captions."""
    if not segments:
        raise ValueError("no verified generated segments were supplied")
    concat = chapter_dir / "generated_visuals.txt"
    concat.write_text(
        "".join(f"file '{path.resolve().as_posix()}'\n" for path in segments),
        encoding="utf-8",
    )
    visual = chapter_dir / "generated_visual.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat),
        "-c", "copy", str(visual),
    ], check=True, timeout=480)
    output = chapter_dir / "chapter.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(visual), "-i", str(audio),
        "-vf", f"ass='{ass_filter(ass)}'",
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "fast", "-crf", "21",
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{duration:.3f}", "-movflags", "+faststart", str(output),
    ], check=True, timeout=900)
    if not output.is_file() or output.stat().st_size < 100_000:
        raise RuntimeError("generated long-form chapter render did not produce a valid MP4")
    return output


__all__ = [
    "load_longform_generated_manifest",
    "prepare_chapter_clip_segments",
    "render_generated_chapter",
]
