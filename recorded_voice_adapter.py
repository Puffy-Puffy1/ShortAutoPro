#!/usr/bin/env python3
"""Optional recorded narration input with opt-in DeepFilterNet denoising."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from subprocess_guard import run_group


def _normalize_for_deepfilter(source: Path, destination: Path) -> Path:
    """DeepFilterNet's documented Python CLI expects a mono WAV at 48 kHz."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    run_group([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(source), "-vn", "-ar", "48000", "-ac", "1",
        "-c:a", "pcm_s16le", str(destination),
    ], check=True, timeout=240)
    if not destination.is_file() or destination.stat().st_size <= 44:
        raise RuntimeError("DEEPFILTERNET_INPUT_CONVERSION_FAILED")
    return destination


def render(source: Path, work: Path) -> Path:
    if not source.is_file() or source.stat().st_size < 1000:
        raise RuntimeError(f"RECORDED_VOICE_INVALID: {source}")
    work.mkdir(parents=True, exist_ok=True)
    normalized = work / "recorded_voice.wav"
    if os.getenv("SAP_AUDIO_DENOISE", "off").strip().lower() == "deepfilternet":
        binary = shutil.which(os.getenv("SAP_DEEPFILTER_BIN", "deepFilter").strip() or "deepFilter")
        if not binary:
            raise RuntimeError(
                "DEEPFILTERNET_NOT_INSTALLED: instale o pacote deepfilternet "
                "e disponibilize o comando deepFilter"
            )
        deepfilter_input = _normalize_for_deepfilter(
            source, work / "deepfilter_input_48k.wav"
        )
        out_dir = work / "deepfilter_output"
        out_dir.mkdir(parents=True, exist_ok=True)
        command = [binary, str(deepfilter_input), "--output-dir", str(out_dir)]
        model = os.getenv("SAP_DEEPFILTER_MODEL", "").strip()
        if model:
            command.extend(["--model-base-dir", model])
        run_group(command, capture_output=True, text=True, check=True,
                  timeout=int(os.getenv("SAP_DEEPFILTER_TIMEOUT_SECONDS", "900")))
        candidates = sorted(
            p for p in out_dir.iterdir()
            if p.is_file() and p.suffix.lower() == ".wav"
        )
        if not candidates:
            raise RuntimeError("DEEPFILTERNET_NO_OUTPUT")
        processed = candidates[0]
    else:
        processed = source
    run_group([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(processed), "-vn", "-ar", "44100", "-ac", "1",
        "-c:a", "pcm_s16le", str(normalized),
    ], check=True, timeout=240)
    if not normalized.is_file() or normalized.stat().st_size <= 44:
        raise RuntimeError("RECORDED_VOICE_CONVERSION_FAILED")
    return normalized


__all__ = ["render"]
