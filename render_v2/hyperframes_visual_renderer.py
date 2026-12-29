#!/usr/bin/env python3
"""Optional HyperFrames visual backend for validated Render V2 jobs.

HyperFrames runs only on desktop/server Linux with Node.js 22+, Chrome and
FFmpeg. Termux keeps the native FFmpeg backend. Audio is muxed by the existing
Render V2 finalization stage, preserving the canonical release gates.
"""
from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from subprocess_guard import run_group

PINNED_CLI = "hyperframes@0.10.59"


def _run(command: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    result = run_group(
        command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, check=False, timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "")[-1800:]
        raise RuntimeError(f"HYPERFRAMES_FAILED:{result.returncode}:{detail}")
    return result


def _safe_asset(job: Path, rel: str) -> Path:
    root = (job / "public").resolve()
    original = root / rel
    if original.is_symlink():
        raise RuntimeError("HYPERFRAMES_ASSET_SYMLINK")
    candidate = original.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise RuntimeError("HYPERFRAMES_ASSET_SCOPE_INVALID") from exc
    if not candidate.is_file():
        raise RuntimeError(f"HYPERFRAMES_ASSET_MISSING:{Path(rel).name}")
    return candidate

def render_visual_hyperframes(job: Path, *, width: int, height: int, fps: int) -> Path:
    if os.getenv("TERMUX_VERSION") or Path("/data/data/com.termux/files/usr").is_dir():
        raise RuntimeError("HYPERFRAMES_UNSUPPORTED_ON_TERMUX: use SAP_RENDER_V2_BACKEND=ffmpeg")
    if not shutil.which("node") or not shutil.which("npx") or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("HYPERFRAMES_RUNTIME_MISSING: requires Node.js 22+, npx, FFmpeg and FFprobe")

    timeline_path = job / "timeline.json"
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    if fps != 30:
        raise RuntimeError("HYPERFRAMES_FPS_UNSUPPORTED: use FFmpeg backend for non-30fps jobs")
    duration = float(timeline.get("duration", 0))
    scenes = timeline.get("scenes", [])
    if duration <= 0 or not isinstance(scenes, list) or not scenes:
        raise RuntimeError("HYPERFRAMES_TIMELINE_INVALID")

    project = job / "hyperframes_project"
    assets_dir = project / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    clips: list[str] = []
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise RuntimeError("HYPERFRAMES_SCENE_INVALID")
        rel = str(scene.get("asset") or "")
        source = _safe_asset(job, rel)
        ext = source.suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".mkv"}:
            raise RuntimeError(f"HYPERFRAMES_ASSET_TYPE_UNSUPPORTED:{ext}")
        target = assets_dir / f"scene_{index:03d}{ext}"
        shutil.copy2(source, target)
        start = max(0.0, float(scene.get("start_time", 0)))
        seconds = max(0.1, float(scene.get("duration", 0)))
        source_uri = "assets/" + target.name
        if ext in {".mp4", ".mov", ".webm", ".mkv"}:
            clips.append(
                f'<video class="clip visual" src="{source_uri}" muted playsinline '
                f'data-start="{start:.6f}" data-duration="{seconds:.6f}" data-track-index="0"></video>'
            )
        else:
            clips.append(
                f'<img class="clip visual" src="{source_uri}" alt="" '
                f'data-start="{start:.6f}" data-duration="{seconds:.6f}" data-track-index="0" />'
            )

    for cue in timeline.get("subtitles", []):
        if not isinstance(cue, dict):
            continue
        start = max(0.0, float(cue.get("start", 0)))
        end = max(start, float(cue.get("end", start)))
        if end <= start:
            continue
        caption = html.escape(str(cue.get("text", "")))
        if not caption:
            continue
        clips.append(
            f'<div class="clip caption" data-start="{start:.6f}" '
            f'data-duration="{end-start:.6f}" data-track-index="2">{caption}</div>'
        )

    document = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width={width},height={height}" />
<title>ShortAutoPro HyperFrames Render</title>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#05070b}}
#root{{position:relative;width:{width}px;height:{height}px;overflow:hidden;background:#05070b}}
.visual{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.caption{{position:absolute;left:6%;right:6%;bottom:9%;padding:2.2% 3%;border-radius:18px;
background:rgba(0,0,0,.72);color:#fff;text-align:center;font:700 {max(24,int(height*.035))}px/1.2 Arial,sans-serif;
text-shadow:0 2px 5px #000;overflow-wrap:anywhere}}
</style>
</head>
<body>
<div id="root" data-composition-id="shortautopro-root" data-start="0"
 data-duration="{duration:.6f}" data-width="{width}" data-height="{height}" data-no-timeline>
{''.join(clips)}
</div>
</body>
</html>
"""
    (project / "index.html").write_text(document, encoding="utf-8")
    _run(["npx", "--yes", PINNED_CLI, "lint"], cwd=project, timeout=300)
    output = job / "rendered.visual.mp4"
    output.unlink(missing_ok=True)
    _run(
        ["npx", "--yes", PINNED_CLI, "render", "--quality", "delivery",
         "--workers", "1", "-o", str(output)],
        cwd=project, timeout=int(os.getenv("SAP_HYPERFRAMES_TIMEOUT_SECONDS", "3600")),
    )
    if not output.is_file() or output.stat().st_size <= 1000:
        raise RuntimeError("HYPERFRAMES_EMPTY_OUTPUT")
    return output
