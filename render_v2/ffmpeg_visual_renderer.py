#!/usr/bin/env python3
"""FFmpeg-native visual backend for ShortAutoPro Render Engine V2.

This is not the legacy renderer. It consumes the exact frozen Render V2
timeline and produces the visual MP4 with native FFmpeg, allowing Termux/
Android to execute Render V2 without a Chromium dependency.

The backend is intentionally acquisition-free and fail-closed:
frozen assets -> per-scene clips -> concat -> frozen ASS burn-in.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from subprocess_guard import run_group


def _read_json(path: Path) -> dict[str, Any]:
    import json
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: root must be object")
    return data


def _record_process_metrics(
    short_id: str,
    stage: str,
    process: Any,
    *,
    status: str,
    **details: Any,
) -> None:
    metrics = getattr(process, "process_metrics", {}) or {}
    elapsed = float(getattr(process, "elapsed_seconds", 0.0) or 0.0)
    try:
        import production_profiler
        production_profiler.record(
            stage,
            elapsed,
            short_id=short_id,
            category="render_process",
            status=status,
            backend="ffmpeg",
            resource_metrics_available=bool(metrics.get("available", False)),
            cpu_user_seconds=metrics.get("cpu_user_seconds"),
            cpu_system_seconds=metrics.get("cpu_system_seconds"),
            peak_rss_mb=metrics.get("peak_rss_mb"),
            peak_rss_bytes=metrics.get("peak_rss_bytes"),
            sample_count=int(metrics.get("sample_count", 0) or 0),
            sampling_interval_seconds=metrics.get("sampling_interval_seconds"),
            **details,
        )
    except Exception:
        # Telemetry must never interrupt rendering or change its quality gates.
        pass


def _run(
    cmd: list[str],
    cwd: Path,
    timeout: int,
    *,
    short_id: str,
    stage: str,
    **details: Any,
):
    try:
        result = run_group(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            collect_metrics=True,
        )
    except subprocess.TimeoutExpired as exc:
        _record_process_metrics(short_id, stage, exc, status="timeout", **details)
        raise
    status = "pass" if result.returncode == 0 else "fail"
    _record_process_metrics(short_id, stage, result, status=status, returncode=result.returncode, **details)
    return result


def _even(value: float) -> int:
    return max(2, int(math.floor(value / 2.0) * 2))


def _safe_zoom(scene: dict[str, Any]) -> float:
    effect = scene.get("effect") or {}
    try:
        z1 = float(effect.get("zoom_start", 1.0) or 1.0)
        z2 = float(effect.get("zoom_end", z1) or z1)
    except (TypeError, ValueError):
        z1 = z2 = 1.0
    return max(1.0, min(1.18, max(z1, z2)))


def _scene_filter(
    scene: dict[str, Any],
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float = 1.0,
) -> str:
    effect = scene.get("effect") or {}
    try:
        start = float(effect.get("zoom_start", 1.0))
        end = float(effect.get("zoom_end", start))
    except (TypeError, ValueError, OverflowError):
        start = end = 1.0
    if not math.isfinite(start):
        start = 1.0
    if not math.isfinite(end):
        end = start
    start = max(1.0, min(1.18, start))
    end = max(start, min(1.18, end))

    # Overscan only as much as this scene needs. The zoom factor used by
    # zoompan compensates for that overscan, so a 1.0 -> 1.0 hold stays at the
    # native crop instead of inheriting an invisible 18% enlargement.
    overscan = max(1.0, end)
    scaled_w = _even(width * overscan)
    scaled_h = _even(height * overscan)
    frames = max(1, int(round(max(0.1, duration) * fps)))
    frame_span = max(1, frames - 1)
    zoom_start = overscan * start
    zoom_end = overscan * end
    step = max(0.0, (zoom_end - zoom_start) / frame_span)
    zoom_expr = f"min(max(zoom,{zoom_start:.5f})+{step:.8f},{zoom_end:.5f})"

    pan = str(effect.get("pan", "center") or "center").strip().lower()
    progress = f"min(max(on/{frame_span},0),1)"
    if pan == "right":
        # Move the crop window from the left side to the right side.
        x_expr = f"(iw-iw/zoom)*{progress}"
    elif pan == "left":
        # Move the crop window from the right side to the left side.
        x_expr = f"(iw-iw/zoom)*(1-{progress})"
    else:
        x_expr = "iw/2-(iw/zoom/2)"

    return (
        f"scale={scaled_w}:{scaled_h}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2"
        f",zoompan=z='{zoom_expr}':"
        f"x='{x_expr}':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={width}x{height}:fps={fps},"
        "setsar=1,format=yuv420p"
    )


def _write_concat_file(path: Path, clips: list[Path]) -> None:
    def quote(value: str) -> str:
        return value.replace("'", "'\\''")

    path.write_text(
        "".join(f"file '{quote(str(p.resolve()))}'\n" for p in clips),
        encoding="utf-8",
    )


def _render_scene(
    *,
    scene: dict[str, Any],
    index: int,
    public_dir: Path,
    output: Path,
    cwd: Path,
    timeout: int,
    width: int,
    height: int,
    fps: int,
    short_id: str,
) -> None:
    asset = public_dir / str(scene["asset"])
    duration = float(scene["duration"])
    if duration <= 0:
        raise RuntimeError(f"RENDER_INPUT_INVALID:scene_{index:02d}:duration")
    if not asset.is_file():
        raise RuntimeError(f"RENDER_ASSET_MISSING:scene_{index:02d}")

    asset_type = str(scene.get("asset_type", "image")).lower()
    filt = _scene_filter(scene, width=width, height=height, fps=fps, duration=duration)

    preset = os.getenv("SAP_RENDER_V2_PRESET", "veryfast")
    crf = os.getenv("SAP_RENDER_V2_CRF", "20")

    if asset_type == "image":
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-loop", "1", "-framerate", str(fps), "-t", f"{duration:.6f}",
            "-i", str(asset), "-vf", filt, "-r", str(fps),
            "-frames:v", str(max(1, round(duration * fps))),
            "-an", "-c:v", "libx264", "-preset", preset,
            "-crf", crf,
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
        ]
    elif asset_type == "video":
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-i", str(asset), "-t", f"{duration:.6f}",
            "-vf", filt, "-r", str(fps), "-an", "-c:v", "libx264",
            "-preset", preset, "-crf", crf,
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
        ]
    else:
        raise RuntimeError(
            f"RENDER_ASSET_INVALID:scene_{index:02d}:asset_type={asset_type}"
        )

    proc = _run(
        cmd, cwd, timeout,
        short_id=short_id, stage="scene_encode", scene_number=index,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFMPEG_SCENE_FAILED:scene_{index:02d}:{(proc.stderr or '')[-1400:]}"
        )
    if not output.is_file() or output.stat().st_size <= 1000:
        raise RuntimeError(f"FFMPEG_SCENE_FAILED:scene_{index:02d}:empty_output")


def render_visual_ffmpeg(job: Path, *, cwd: Path) -> Path:
    """Render the frozen V2 timeline using FFmpeg only."""
    timeline = _read_json(job / "timeline.json")
    scenes = timeline.get("scenes") or []
    if not scenes:
        raise RuntimeError("RENDER_INPUT_INVALID:no_scenes")

    width = int(timeline.get("width", 1080) or 1080)
    height = int(timeline.get("height", 1920) or 1920)
    fps = int(timeline.get("fps", 30) or 30)
    if width < 480 or height < 480 or width % 2 or height % 2:
        raise RuntimeError("RENDER_INPUT_INVALID:timeline_dimensions")
    if not 20 <= fps <= 60:
        raise RuntimeError("RENDER_INPUT_INVALID:timeline_fps")

    short_id = job.parent.name
    public_dir = job / "public"
    work = job / "ffmpeg_visual"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    timeout = int(os.getenv("SAP_RENDER_V2_FFMPEG_SCENE_TIMEOUT_SECONDS", "600"))
    clips: list[Path] = []

    for index, scene in enumerate(scenes, 1):
        clip = work / f"scene_{index:03d}.mp4"
        _render_scene(
            scene=scene,
            index=index,
            public_dir=public_dir,
            output=clip,
            cwd=cwd,
            timeout=timeout,
            width=width,
            height=height,
            fps=fps,
            short_id=short_id,
        )
        clips.append(clip)

    concat_file = work / "concat.txt"
    _write_concat_file(concat_file, clips)

    visual = job / "rendered.visual.mp4"
    visual.unlink(missing_ok=True)

    concat_proc = _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-c", "copy", "-movflags", "+faststart", str(visual),
        ],
        cwd,
        int(os.getenv("SAP_RENDER_V2_FFMPEG_CONCAT_TIMEOUT_SECONDS", "900")),
        short_id=short_id,
        stage="concat",
    )
    if concat_proc.returncode != 0:
        raise RuntimeError(
            f"FFMPEG_CONCAT_FAILED:{(concat_proc.stderr or '')[-1600:]}"
        )
    if not visual.is_file() or visual.stat().st_size <= 1000:
        raise RuntimeError("FFMPEG_CONCAT_FAILED:empty_output")

    subtitle_path = job / "subtitles" / f"{job.parent.name}.ass"
    if not subtitle_path.is_file():
        raise RuntimeError("SUBTITLE_INVALID:frozen_ass_missing")

    subtitled = job / "rendered.visual.subtitled.mp4"
    subtitle_filter = f"ass={subtitle_path.as_posix()}"
    subtitle_proc = _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(visual), "-vf", subtitle_filter, "-r", str(fps),
            "-c:v", "libx264", "-preset", os.getenv("SAP_RENDER_V2_PRESET", "veryfast"),
            "-crf", os.getenv("SAP_RENDER_V2_CRF", "20"),
            "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
            str(subtitled),
        ],
        cwd,
        int(os.getenv("SAP_RENDER_V2_FFMPEG_SUBTITLE_TIMEOUT_SECONDS", "900")),
        short_id=short_id,
        stage="subtitle_burnin",
    )
    if subtitle_proc.returncode != 0:
        raise RuntimeError(
            f"SUBTITLE_RENDER_FAILED:{(subtitle_proc.stderr or '')[-1600:]}"
        )
    if not subtitled.is_file() or subtitled.stat().st_size <= 1000:
        raise RuntimeError("SUBTITLE_RENDER_FAILED:empty_output")
    os.replace(subtitled, visual)
    shutil.rmtree(work, ignore_errors=True)
    return visual
