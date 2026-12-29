#!/usr/bin/env python3
"""Explicit, lazy-loaded image processors; default path stays dependency-free."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from subprocess_guard import run_group

_REMBG_SESSIONS: dict[str, Any] = {}


def available_ram_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _require_memory() -> None:
    available = available_ram_mb()
    minimum = max(512, min(8192, int(os.getenv("SAP_OPTIONAL_VISION_MIN_FREE_MB", "1400"))))
    if available is not None and available < minimum:
        raise RuntimeError(
            f"OPTIONAL_PROCESSOR_LOW_MEMORY: {available}MB disponíveis; "
            f"mínimo configurado {minimum}MB"
        )


def _upscale_realesrgan(source: Path, destination: Path) -> dict[str, Any]:
    binary = str(os.getenv("SAP_REALESRGAN_BIN", "")).strip()
    if not binary:
        raise RuntimeError(
            "REALESRGAN_NOT_CONFIGURED: instale uma build compatível "
            "realesrgan-ncnn-vulkan e defina SAP_REALESRGAN_BIN"
        )
    executable = shutil.which(binary) or (binary if Path(binary).is_file() else "")
    if not executable:
        raise RuntimeError(f"REALESRGAN_BINARY_NOT_FOUND: {binary}")
    scale = str(os.getenv("SAP_REALESRGAN_SCALE", "2")).strip()
    if scale not in {"2", "3", "4"}:
        scale = "2"
    tile = str(os.getenv("SAP_REALESRGAN_TILE", "256")).strip()
    if not tile.isdigit():
        tile = "256"
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        executable, "-i", str(source), "-o", str(destination),
        "-n", os.getenv("SAP_REALESRGAN_MODEL", "realesrgan-x4plus"),
        "-s", scale, "-t", tile,
    ]
    result = run_group(command, capture_output=True, text=True, check=False,
                       timeout=int(os.getenv("SAP_REALESRGAN_TIMEOUT_SECONDS", "900")))
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size < 1000:
        raise RuntimeError(f"REALESRGAN_FAILED: {(result.stderr or '')[-900:]}")
    return {"name": "Real-ESRGAN", "scale": scale, "path": str(destination)}


def _remove_background_rembg(source: Path, destination: Path) -> dict[str, Any]:
    try:
        from rembg import new_session, remove
    except ImportError as exc:
        raise RuntimeError("REMBG_NOT_INSTALLED: pip install 'rembg[cpu]'") from exc
    model = os.getenv("SAP_REMBG_MODEL", "u2netp").strip() or "u2netp"
    session = _REMBG_SESSIONS.get(model)
    if session is None:
        session = new_session(model)
        _REMBG_SESSIONS[model] = session
    destination.parent.mkdir(parents=True, exist_ok=True)
    output = remove(source.read_bytes(), session=session, force_return_bytes=True)
    if not isinstance(output, (bytes, bytearray)) or len(output) < 100:
        raise RuntimeError("REMBG_FAILED: saída RGBA inválida")
    destination.write_bytes(output)
    return {"name": "rembg", "model": model, "path": str(destination), "alpha": True}


def process_image_for_render(source: Path, output_dir: Path, *,
                             creative_style: str, scene: dict[str, Any]) -> dict[str, Any]:
    """Return a derivative only when the user explicitly enables an optional processor."""
    use_upscale = os.getenv("SAP_REALESRGAN", "0").strip() == "1"
    use_cutout = os.getenv("SAP_REMBG", "0").strip() == "1"
    if not use_upscale and not use_cutout:
        return {"path": source, "derived": False, "processors": []}
    style = str(creative_style or "").strip().lower()
    scene_kind = str(scene.get("visual_mode") or "").strip().lower()
    shot = str(scene.get("shot_type") or "").strip().lower()
    eligible_cutout = (
        style in {"vox_explainer", "paper"}
        and (scene_kind in {"human_context", "object"} or shot in {"portrait", "detail"})
    )
    if use_cutout and not eligible_cutout:
        use_cutout = False
    if not use_upscale and not use_cutout:
        return {"path": source, "derived": False, "processors": [], "reason": "no_eligible_scene"}
    _require_memory()
    current = source
    processors = []
    output_dir.mkdir(parents=True, exist_ok=True)
    if use_upscale:
        destination = output_dir / f"{source.stem}.realesrgan.png"
        step = _upscale_realesrgan(current, destination)
        current = destination
        processors.append(step)
    if use_cutout:
        destination = output_dir / f"{source.stem}.cutout.png"
        step = _remove_background_rembg(current, destination)
        current = destination
        processors.append(step)
    return {"path": current, "derived": True, "processors": processors,
            "cutout": any(item.get("alpha") for item in processors)}


__all__ = ["available_ram_mb", "process_image_for_render"]
