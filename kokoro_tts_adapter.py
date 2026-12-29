#!/usr/bin/env python3
"""Optional offline Kokoro-82M adapter for Brazilian Portuguese narration."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from subprocess_guard import run_group

PT_BR_VOICES = {"pf_dora", "pm_alex", "pm_santa"}


def _write_pipeline_audio(pipeline: Any, text: str, voice: str, target: Path) -> None:
    import numpy as np
    import soundfile as sf

    pieces = []
    for _graphemes, _phonemes, audio in pipeline(text, voice=voice, speed=1.0):
        if hasattr(audio, "detach"):
            audio = audio.detach().cpu().numpy()
        array = np.asarray(audio, dtype=np.float32).reshape(-1)
        if array.size:
            pieces.append(array)
    if not pieces:
        raise RuntimeError("KOKORO_EMPTY_OUTPUT")
    sf.write(str(target), np.concatenate(pieces), 24000, subtype="PCM_16")


def render(text: str, chunks: list[dict[str, Any]], work: Path, env: dict[str, str]) -> Path:
    try:
        from optional_visual_processors import available_ram_mb
        available = available_ram_mb()
        minimum = max(768, min(8192, int(os.getenv("SAP_KOKORO_MIN_FREE_MB", "1800"))))
        if available is not None and available < minimum:
            raise RuntimeError(
                f"KOKORO_LOW_MEMORY: {available}MB disponíveis; mínimo configurado {minimum}MB"
            )
        from kokoro import KPipeline
        import soundfile  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "KOKORO_NOT_INSTALLED: execute python tools/install_optional_processors.py --kokoro"
        ) from exc

    voice = os.getenv("SAP_KOKORO_VOICE", "pf_dora").strip() or "pf_dora"
    if voice not in PT_BR_VOICES:
        raise RuntimeError(
            "KOKORO_VOICE_INVALID: vozes pt-BR aceitas: pf_dora, pm_alex, pm_santa"
        )
    try:
        pipeline = KPipeline(lang_code="p", device=os.getenv("SAP_KOKORO_DEVICE", "cpu"))
    except TypeError:
        pipeline = KPipeline(lang_code="p")
    work.mkdir(parents=True, exist_ok=True)
    items = chunks if chunks else [{"text": text, "tempo": 1.0, "pause_ms": 120}]
    wavs: list[Path] = []
    for index, item in enumerate(items, 1):
        phrase = str(item.get("tts_text") or item.get("text") or "").strip()
        if not phrase:
            continue
        # Keep synthesis chunks bounded so the 82M model does not retain a long
        # utterance graph on low-RAM devices.
        if len(phrase) > 1400:
            raise RuntimeError(f"KOKORO_CHUNK_TOO_LONG: chunk {index} tem mais de 1400 caracteres")
        raw = work / f"kokoro_{index:03d}.wav"
        _write_pipeline_audio(pipeline, phrase, voice, raw)
        tempo = max(0.90, min(1.10, float(item.get("tempo", 1.0) or 1.0)))
        pause = max(0, min(700, int(item.get("pause_ms", 120) or 120))) / 1000.0
        final = work / f"kokoro_{index:03d}_ready.wav"
        run_group([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw), "-af",
            f"atempo={tempo:.4f},aresample=44100,apad=pad_dur={pause:.3f}",
            "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(final),
        ], check=True, timeout=180)
        wavs.append(final)
    if not wavs:
        raise RuntimeError("KOKORO_NO_VALID_CHUNKS")
    concat = work / "kokoro_chunks.txt"
    concat.write_text("".join(
        "file '" + str(path).replace("'", "'\\''") + "'\n" for path in wavs
    ), encoding="utf-8")
    output = work / "kokoro_speech.wav"
    run_group([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat),
        "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(output),
    ], check=True, timeout=240)
    if not output.is_file() or output.stat().st_size <= 44:
        raise RuntimeError("KOKORO_WAV_INVALID")
    return output


__all__ = ["render", "PT_BR_VOICES"]
