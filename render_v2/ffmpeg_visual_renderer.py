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
import functools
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
    preserve_alpha: bool = False,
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

    # Fit/crop once to the target canvas. zoompan then applies only the
    # planned zoom; a 1.0 -> 1.0 hold remains at the native framing instead of
    # inheriting a hidden overscan enlargement.
    scaled_w = width
    scaled_h = height
    frames = max(1, int(round(max(0.1, duration) * fps)))
    frame_span = max(1, frames - 1)
    step = max(0.0, (end - start) / frame_span)
    zoom_expr = f"min(max(zoom,{start:.5f})+{step:.8f},{end:.5f})"

    pan = str(effect.get("pan", "center") or "center").strip().lower()
    progress = f"min(max(on/{frame_span},0),1)"
    if pan == "continuous":
        try:
            pan_start = max(0.0, min(1.0, float(effect.get("pan_start", 0.12))))
            pan_end = max(pan_start, min(1.0, float(effect.get("pan_end", 0.74))))
        except (TypeError, ValueError):
            pan_start, pan_end = 0.12, 0.74
        x_expr = f"(iw-iw/zoom)*({pan_start:.5f}+({pan_end:.5f}-{pan_start:.5f})*{progress})"
    elif pan == "right":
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
        "setsar=1," + ("format=rgba" if preserve_alpha else "format=yuv420p")
    )


def _write_concat_file(path: Path, clips: list[Path]) -> None:
    def quote(value: str) -> str:
        return value.replace("'", "'\\''")

    path.write_text(
        "".join(f"file '{quote(str(p.resolve()))}'\n" for p in clips),
        encoding="utf-8",
    )


def _color_lut_filter() -> str:
    """Resolve a small local .cube LUT; no download or heavyweight package is required."""
    requested = os.getenv("SAP_COLOR_LUT", "cinematic_soft").strip()
    if not requested or requested.lower() in {"none", "off", "0", "false"}:
        return ""
    candidate = Path(requested).expanduser()
    if not candidate.is_absolute():
        if candidate.suffix.lower() != ".cube":
            candidate = candidate.with_suffix(".cube")
        configured_base = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro"))
        candidates = [
            configured_base / "assets" / "luts" / candidate.name,
            Path(__file__).resolve().parents[1] / "assets" / "luts" / candidate.name,
        ]
        candidate = next((item for item in candidates if item.is_file()), candidates[0])
    candidate = candidate.resolve()
    if candidate.suffix.lower() != ".cube" or not candidate.is_file():
        raise RuntimeError(f"COLOR_LUT_MISSING:{candidate}")
    if candidate.stat().st_size > 2 * 1024 * 1024:
        raise RuntimeError("COLOR_LUT_TOO_LARGE")
    return f"lut3d=file='{_escape_filter_path(str(candidate))}':interp=tetrahedral"


@functools.lru_cache(maxsize=1)
def _ffmpeg_has_drawtext() -> bool:
    """Detect optional libfreetype support before adding drawtext filters."""
    executable = shutil.which("ffmpeg") or "ffmpeg"
    try:
        result = subprocess.run(
            [executable, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        return False
    return any(
        len(parts) >= 2 and parts[1] == "drawtext"
        for parts in (line.split() for line in result.stdout.splitlines())
    )


def _fontfile_filter() -> str:
    requested = os.getenv("SAP_FONT_FILE", "").strip()
    family = os.getenv("SAP_STUDIO_FONT", "Montserrat").strip().lower()
    root = Path(os.getenv("SAP_FONT_INSTALL_DIR", Path.home() / ".local" / "share" / "fonts" / "ShortAutoPro")).expanduser()
    preferred = "Poppins-Bold.ttf" if family.startswith("poppins") else "Montserrat[wght].ttf"
    alternate = "Montserrat[wght].ttf" if preferred.startswith("Poppins") else "Poppins-Bold.ttf"
    candidates = [Path(requested).expanduser()] if requested else []
    candidates.extend([root / preferred, root / alternate])
    for item in candidates:
        if item.is_file():
            return f"fontfile='{_escape_filter_path(str(item.resolve()))}':"
    return ""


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
    cutout = bool(scene.get("cutout", False)) and asset_type == "image"
    filt = _scene_filter(
        scene, width=width, height=height, fps=fps,
        duration=duration, preserve_alpha=False,
    )
    lut = _color_lut_filter()
    if lut:
        filt = filt + "," + lut

    creative_style = str(scene.get("creative_style", "documentary"))
    overlay_filters = _overlay_filters(
        scene, creative_style, width, height,
        Path(str(scene.get("overlay_dir") or output.parent)), index,
    )
    if overlay_filters:
        filt = filt + "," + overlay_filters

    extra_assets: list[tuple[str, Path]] = []
    map_rel = str(scene.get("map_asset") or "").strip()
    if map_rel:
        map_path = (public_dir / map_rel).resolve()
        try:
            map_path.relative_to(public_dir.resolve())
        except ValueError:
            raise RuntimeError(f"RENDER_ASSET_SCOPE_INVALID:map_scene_{index:02d}")
        if map_path.is_file() and map_path.stat().st_size > 1000:
            extra_assets.append(("map", map_path))

    overlay = scene.get("overlay") or {}
    emoji_rel = str(overlay.get("emoji_asset") or "").strip() if isinstance(overlay, dict) else ""
    if emoji_rel:
        emoji_path = (public_dir / emoji_rel).resolve()
        try:
            emoji_path.relative_to(public_dir.resolve())
        except ValueError:
            raise RuntimeError(f"RENDER_ASSET_SCOPE_INVALID:emoji_scene_{index:02d}")
        if emoji_path.is_file() and emoji_path.stat().st_size > 80:
            extra_assets.append(("emoji", emoji_path))

    lucide_rel = str(overlay.get("lucide_asset") or "").strip() if isinstance(overlay, dict) else ""
    if lucide_rel:
        lucide_path = (public_dir / lucide_rel).resolve()
        try:
            lucide_path.relative_to(public_dir.resolve())
        except ValueError:
            raise RuntimeError(f"RENDER_ASSET_SCOPE_INVALID:lucide_scene_{index:02d}")
        if lucide_path.is_file() and lucide_path.stat().st_size > 80:
            extra_assets.append(("icon", lucide_path))

    preset = os.getenv("SAP_RENDER_V2_PRESET", "veryfast")
    crf = os.getenv("SAP_RENDER_V2_CRF", "20")
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if asset_type == "image":
        command.extend(["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.6f}", "-i", str(asset)])
    elif asset_type == "video":
        command.extend(["-stream_loop", "-1", "-i", str(asset), "-t", f"{duration:.6f}"])
    else:
        raise RuntimeError(f"RENDER_ASSET_INVALID:scene_{index:02d}:asset_type={asset_type}")

    for _kind, extra_path in extra_assets:
        command.extend(["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.6f}", "-i", str(extra_path)])

    filter_parts: list[str] = []
    if cutout:
        cutout_background = "0xE9D8BC" if creative_style == "paper" else "0x071B33"
        filter_parts.extend([
            f"color=c={cutout_background}:s={width}x{height}:r={fps}:d={duration:.6f}[sap_paper_bg]",
            f"[0:v]scale={max(220, int(width * 0.72))}:{max(280, int(height * 0.70))}:force_original_aspect_ratio=decrease,format=rgba[sap_cutout_fg]",
            "[sap_paper_bg][sap_cutout_fg]overlay=(W-w)/2:(H-h)/2:eof_action=repeat:format=auto[sap_paper_composite]",
            f"[sap_paper_composite]{filt}[sap_base_0]",
        ])
        current_label = "sap_base_0"
    else:
        filter_parts.append(f"[0:v]{filt}[sap_base_0]")
        current_label = "sap_base_0"

    next_input = 1
    extra_index = 0
    for kind, _extra_path in extra_assets:
        label = f"sap_{kind}_{index}"
        if kind == "map":
            scale_filter = f"scale={max(180, int(width * 0.30))}:{max(94, int(height * 0.145))}:force_original_aspect_ratio=decrease,format=rgba"
            x_expr = "W-w-34"
            y_expr = "H-h-360"
        elif kind == "icon":
            scale_filter = f"scale={max(34, int(width * 0.052))}:{max(34, int(width * 0.052))}:force_original_aspect_ratio=decrease,format=rgba"
            x_expr = "W-w-104+2*sin(t*6)"
            y_expr = f"{max(170, int(height * 0.205))}+1.5*sin(t*6)"
        else:
            scale_filter = f"scale={max(52, int(width * 0.075))}:{max(52, int(width * 0.075))}:force_original_aspect_ratio=decrease,format=rgba"
            x_expr = "W-w-38"
            y_expr = f"{max(170, int(height * 0.205))}"
        filter_parts.append(f"[{next_input}:v]{scale_filter}[{label}_img]")
        out_label = f"sap_composite_{index}_{extra_index}"
        filter_parts.append(
            f"[{current_label}][{label}_img]overlay=x={x_expr}:y={y_expr}:"
            f"eof_action=repeat:repeatlast=1:format=auto[{out_label}]"
        )
        current_label = out_label
        next_input += 1
        extra_index += 1

    if cutout or extra_assets:
        command.extend([
            "-filter_complex", ";".join(filter_parts),
            "-map", f"[{current_label}]",
        ])
    else:
        command.extend(["-vf", filt])

    command.extend([
        "-r", str(fps),
        "-frames:v", str(max(1, round(duration * fps))),
        "-an", "-c:v", "libx264", "-preset", preset,
        "-crf", crf, "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(output),
    ])

    proc = _run(
        command, cwd, timeout,
        short_id=short_id, stage="scene_encode", scene_number=index,
        map_overlay=bool(map_rel), emoji_overlay=bool(emoji_rel), cutout=cutout,
        color_lut=bool(lut),
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFMPEG_SCENE_FAILED:scene_{index:02d}:{(proc.stderr or '')[-1400:]}"
        )
    if not output.is_file() or output.stat().st_size <= 1000:
        raise RuntimeError(f"FFMPEG_SCENE_FAILED:scene_{index:02d}:empty_output")



def _escape_filter_path(value: str) -> str:
    """Escape a local path for FFmpeg's filter option parser."""
    return (
        str(value).replace("\\", "\\\\").replace(":", "\\:")
        .replace("'", "\\'").replace(",", "\\,").replace("[", "\\[").replace("]", "\\]")
    )


def _overlay_filters(scene: dict[str, Any], creative_style: str, width: int, height: int, output_dir: Path, index: int) -> str:
    """Build headings, Vox callouts and map labels from frozen scene metadata."""
    overlay = scene.get("overlay") if isinstance(scene.get("overlay"), dict) else {}
    headline = str(overlay.get("headline") or "").strip()
    eyebrow = str(overlay.get("eyebrow") or "").strip()
    style = str(creative_style or "documentary").strip().lower()
    output_dir.mkdir(parents=True, exist_ok=True)
    filters: list[str] = []
    supports_drawtext = _ffmpeg_has_drawtext()
    fontfile = _fontfile_filter() if supports_drawtext else ""
    margin = max(32, int(width * 0.055))
    top = max(48, int(height * 0.06))
    panel_h = max(126, int(height * 0.115))
    title_size = max(28, int(width * 0.037))
    eyebrow_size = max(17, int(width * 0.018))

    if headline and style in {"vox_explainer", "paper", "one_take"}:
        eyebrow_file = output_dir / f"overlay_{index:03d}_eyebrow.txt"
        headline_file = output_dir / f"overlay_{index:03d}_headline.txt"
        eyebrow_file.write_text(eyebrow[:70], encoding="utf-8")
        headline_file.write_text(headline[:90], encoding="utf-8")
        eyebrow_path = _escape_filter_path(str(eyebrow_file.resolve()))
        headline_path = _escape_filter_path(str(headline_file.resolve()))

        if style == "vox_explainer":
            panel = f"drawbox=x={margin}:y={top}:w={width - margin * 2}:h={panel_h}:color=0x071B33@0.93:t=fill"
            accent = f"drawbox=x={margin}:y={top}:w={max(8, int(width * 0.012))}:h={panel_h}:color=0xF5C542@1:t=fill"
            title_color, eyebrow_color = "white", "0xF5C542"
        elif style == "paper":
            panel = f"drawbox=x={margin}:y={top}:w={width - margin * 2}:h={panel_h}:color=0xE9D8BC@0.97:t=fill"
            accent = f"drawbox=x={margin + 12}:y={top + 12}:w={max(6, int(width * 0.008))}:h={panel_h - 24}:color=0xD96A3B@1:t=fill"
            title_color, eyebrow_color = "0x3B2B1D", "0xA74D2E"
        else:
            panel = f"drawbox=x={margin}:y={top}:w={width - margin * 2}:h={int(panel_h * 0.76)}:color=0x07111E@0.56:t=fill"
            accent = ""
            title_color, eyebrow_color = "white", "0xB9D9EA"

        text_y = top + int(panel_h * 0.22)
        title_y = top + int(panel_h * 0.51)
        filters.append(panel)
        if accent:
            filters.append(accent)
        if supports_drawtext:
            if eyebrow:
                filters.append(
                    f"drawtext={fontfile}textfile='{eyebrow_path}':expansion=none:fontcolor={eyebrow_color}:fontsize={eyebrow_size}:x={margin + 28}:y={text_y}"
                )
            filters.append(
                f"drawtext={fontfile}textfile='{headline_path}':expansion=none:fontcolor={title_color}:fontsize={title_size}:x={margin + 28}:y={title_y}:shadowcolor=black@0.18:shadowx=1:shadowy=2"
            )

    callout = overlay.get("callout") if isinstance(overlay.get("callout"), dict) else {}
    callout_label = str(callout.get("label") or "").strip()
    if callout_label and style == "vox_explainer":
        callout_file = output_dir / f"overlay_{index:03d}_callout.txt"
        callout_file.write_text(callout_label[:24], encoding="utf-8")
        callout_path = _escape_filter_path(str(callout_file.resolve()))
        callout_y = top + panel_h + 16
        callout_width = max(210, int(width * 0.25))
        filters.append(
            f"drawbox=x={margin}:y={callout_y}:w={callout_width}:h=46:color=0x071B33@0.88:t=fill"
        )
        # A short gold outline pulse keeps the callout noticeable without flashing
        # continuously or introducing a heavy animation dependency on Termux.
        filters.append(
            f"drawbox=x={margin}:y={callout_y}:w={callout_width}:h=46:color=0xF5C542@0.92:t=2:enable='lt(mod(t,2.2),0.20)'"
        )
        if supports_drawtext:
            filters.append(
                f"drawtext={fontfile}textfile='{callout_path}':expansion=none:fontcolor=0xF5C542:fontsize={max(16, int(width * 0.019))}:x={margin + 18}:y={callout_y + 12}"
            )

    map_label = str(scene.get("map_label") or "").strip()
    if map_label and supports_drawtext:
        map_label_file = output_dir / f"map_label_{index:03d}.txt"
        map_label_file.write_text(map_label[:36], encoding="utf-8")
        map_label_path = _escape_filter_path(str(map_label_file.resolve()))
        filters.append(
            f"drawtext={fontfile}textfile='{map_label_path}':expansion=none:fontcolor=white:fontsize={max(18, int(width * 0.022))}:x=w-tw-46:y=h-310:box=1:boxcolor=0x071B33@0.85:boxborderw=8"
        )
    return ",".join(filters)


def _build_xfade_filter_chain(durations: list[float], transition: str, transition_duration: float, fps: int = 30) -> tuple[str, str]:
    """Build a sequential xfade graph while preserving the sum of scene durations."""
    if len(durations) < 2 or transition_duration <= 0:
        raise ValueError("xfade requires at least two clips and a positive duration")
    if transition not in {"fade", "wipeleft", "wiperight", "smoothleft", "smoothright"}:
        raise ValueError("unsupported xfade transition")
    if any(value <= transition_duration for value in durations):
        raise ValueError("xfade transition is longer than a scene")
    filters = []
    for index in range(len(durations)):
        filters.append(
            f"[{index}:v]settb=AVTB,setpts=PTS-STARTPTS,fps={fps},setsar=1,format=yuv420p[v{index}]"
        )
    frame_durations = [max(1, round(value * fps)) / fps for value in durations]
    transition_frames = max(1, round(transition_duration * fps))
    transition_duration = transition_frames / fps
    if any(value <= transition_duration for value in frame_durations):
        raise ValueError("xfade transition is longer than a scene")
    current = "v0"
    elapsed = frame_durations[0]
    for index in range(1, len(frame_durations)):
        offset = elapsed if index == 1 else elapsed - transition_duration
        next_label = f"mix{index}"
        filters.append(
            f"[{current}][v{index}]xfade=transition={transition}:duration={transition_duration:.6f}:offset={offset:.6f}[{next_label}]"
        )
        current = next_label
        elapsed += frame_durations[index]
    return ";".join(filters), f"[{current}]"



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
    creative_style = str(timeline.get("creative_style", "documentary") or "documentary").strip().lower()
    transition_name = str(timeline.get("transition", "cut") or "cut").strip().lower()
    transition_duration = max(0.0, min(0.6, float(timeline.get("transition_duration", 0.0) or 0.0)))
    if transition_duration > 0:
        transition_duration = max(1, round(transition_duration * fps)) / fps
    transition_enabled = transition_name != "cut" and transition_duration > 0 and len(scenes) > 1
    public_dir = job / "public"
    work = job / "ffmpeg_visual"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    timeout = int(os.getenv("SAP_RENDER_V2_FFMPEG_SCENE_TIMEOUT_SECONDS", "600"))
    clips: list[Path] = []

    original_durations = [float(scene.get("duration", 0.0) or 0.0) for scene in scenes]
    for index, scene in enumerate(scenes, 1):
        clip = work / f"scene_{index:03d}.mp4"
        render_scene = dict(scene)
        if transition_enabled and (index == 1 or index >= 3):
            render_scene["duration"] = max(1, round(original_durations[index - 1] * fps)) / fps + transition_duration
        render_scene["creative_style"] = creative_style
        render_scene["overlay"] = scene.get("overlay", {})
        render_scene["overlay_dir"] = str(work)
        _render_scene(
            scene=render_scene,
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

    visual = job / "rendered.visual.mp4"
    visual.unlink(missing_ok=True)

    if transition_enabled:
        graph, output_label = _build_xfade_filter_chain(
            original_durations, transition_name, transition_duration, fps=fps
        )
        command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        for clip in clips:
            command.extend(["-i", str(clip)])
        command.extend([
            "-filter_complex", graph, "-map", output_label,
            "-r", str(fps), "-an", "-c:v", "libx264",
            "-preset", os.getenv("SAP_RENDER_V2_PRESET", "veryfast"),
            "-crf", os.getenv("SAP_RENDER_V2_CRF", "20"),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(visual),
        ])
        concat_proc = _run(
            command, cwd,
            int(os.getenv("SAP_RENDER_V2_FFMPEG_CONCAT_TIMEOUT_SECONDS", "900")),
            short_id=short_id, stage="style_xfade",
        )
        failure_prefix = "FFMPEG_XFADE_FAILED"
    else:
        concat_file = work / "concat.txt"
        _write_concat_file(concat_file, clips)
        concat_proc = _run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
                "-c", "copy", "-movflags", "+faststart", str(visual),
            ],
            cwd,
            int(os.getenv("SAP_RENDER_V2_FFMPEG_CONCAT_TIMEOUT_SECONDS", "900")),
            short_id=short_id, stage="concat",
        )
        failure_prefix = "FFMPEG_CONCAT_FAILED"

    if concat_proc.returncode != 0:
        raise RuntimeError(f"{failure_prefix}:{(concat_proc.stderr or '')[-1600:]}")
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
