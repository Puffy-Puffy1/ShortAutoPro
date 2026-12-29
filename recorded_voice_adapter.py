#!/usr/bin/env python3
"""Optional recorded narration input with opt-in DeepFilterNet denoising."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from subprocess_guard import run_group


def render(source: Path, work: Path) -> Path:
    if not source.is_file() or source.stat().st_size < 1000:
        raise RuntimeError(f"RECORDED_VOICE_INVALID: {source}")
    work.mkdir(parents=True, exist_ok=True)
    normalized = work / "recorded_voice.wav"
    if os.getenv("SAP_AUDIO_DENOISE", "off").strip().lower() == "deepfilternet":
        binary = shutil.which("deepFilter")
        if not binary:
            raise RuntimeError(
                "DEEPFILTERNET_NOT_INSTALLED: instale DeepFilterNet e o comando deepFilter"
            )
        out_dir = work / "deepfilter_output"
        out_dir.mkdir(parents=True, exist_ok=True)
        command = [binary, str(source), "--output-dir", str(out_dir)]
        model = os.getenv("SAP_DEEPFILTER_MODEL", "").strip()
        if model:
            command.extend(["--model-base-dir", model])
        run_group(command, capture_output=True, text=True, check=True,
                  timeout=int(os.getenv("SAP_DEEPFILTER_TIMEOUT_SECONDS", "900")))
        candidates = sorted(
            p for p in out_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".wav", ".flac"}
        )
        if not candidates:
            raise RuntimeError("DEEPFILTERNET_NO_OUTPUT")
        processed = candidates[0]
    else:
        processed = source
    run_group([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(processed), "-ar", "44100", "-ac", "1",
        "-c:a", "pcm_s16le", str(normalized),
    ], check=True, timeout=240)
    if not normalized.is_file() or normalized.stat().st_size <= 44:
        raise RuntimeError("RECORDED_VOICE_CONVERSION_FAILED")
    return normalized


__all__ = ["render"]
