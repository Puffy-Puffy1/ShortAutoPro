#!/usr/bin/env python3
"""Optional Edge TTS adapter for the canonical ShortAutoPro audio stage.

Piper remains the default/offline engine. Edge TTS is explicitly selected and
requires internet access; this adapter never silently uploads audio or text.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from subprocess_guard import run_group


def _run(command: list[str], *, timeout: int = 180) -> None:
    result = run_group(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "")[-900:]
        raise RuntimeError(f"EDGE_TTS_FAILED:{result.returncode}:{detail}")


def render(text: str, chunks: list[dict[str, Any]], work: Path, env: dict[str, str]) -> Path:
    """Synthesize speech chunks to WAV and join them with the directed pauses."""
    binary = shutil.which("edge-tts")
    ffmpeg = shutil.which("ffmpeg")
    if not binary or not ffmpeg:
        raise RuntimeError("EDGE_TTS_UNAVAILABLE: install edge-tts and FFmpeg")
    voice = (env.get("SAP_EDGE_TTS_VOICE") or "pt-BR-FranciscaNeural").strip()
    rate = (env.get("SAP_EDGE_TTS_RATE") or "+0%").strip()
    volume = (env.get("SAP_EDGE_TTS_VOLUME") or "+0%").strip()
    pitch = (env.get("SAP_EDGE_TTS_PITCH") or "+0Hz").strip()
    if len(voice) > 100 or any(c.isspace() for c in voice):
        raise RuntimeError("EDGE_TTS_INVALID_VOICE")
    if len(rate) > 16 or len(volume) > 16 or len(pitch) > 16:
        raise RuntimeError("EDGE_TTS_INVALID_VOICE_SETTINGS")

    if chunks:\n        items = chunks\n    else:\n        # Edge TTS has per-request text limits; split long narration at sentence\n        # boundaries and then at whitespace without dropping any characters.\n        sentences = re.split(r"(?<=[.!?])\\s+", text.strip())\n        pieces: list[str] = []\n        current = ""\n        for sentence in sentences:\n            while len(sentence) > 2800:\n                cut = sentence.rfind(" ", 0, 2800)\n                cut = cut if cut > 0 else 2800\n                pieces.append(sentence[:cut].strip())\n                sentence = sentence[cut:].strip()\n            candidate = (current + " " + sentence).strip()\n            if current and len(candidate) > 2800:\n                pieces.append(current)\n                current = sentence\n            else:\n                current = candidate\n        if current:\n            pieces.append(current)\n        items = [{"text": part, "tts_text": part, "tempo": 1.0, "pause_ms": 120}\n                 for part in pieces if part]
    wavs: list[Path] = []
    for index, item in enumerate(items, 1):
        phrase = str(item.get("tts_text") or item.get("text") or "").strip()
        if not phrase:
            continue
        mp3 = work / f"edge_{index:03d}.mp3"
        wav = work / f"edge_{index:03d}.wav"
        _run([
            binary, "--voice", voice, f"--rate={rate}", f"--volume={volume}",
            f"--pitch={pitch}", "--text", phrase, "--write-media", str(mp3),
        ])
        if not mp3.is_file() or mp3.stat().st_size <= 512:
            raise RuntimeError(f"EDGE_TTS_EMPTY_AUDIO:chunk_{index}")
        try:
            tempo = max(0.90, min(1.10, float(item.get("tempo", 1.0) or 1.0)))
        except (TypeError, ValueError):
            tempo = 1.0
        try:
            pause = max(0, min(700, int(item.get("pause_ms", 150) or 0))) / 1000
        except (TypeError, ValueError):
            pause = 0.15
        audio_filter = f"atempo={tempo:.4f},aresample=44100,apad=pad_dur={pause:.3f}"
        _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3),
            "-af", audio_filter, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
            str(wav),
        ], timeout=180)
        if not wav.is_file() or wav.stat().st_size <= 44:
            raise RuntimeError(f"EDGE_TTS_INVALID_WAV:chunk_{index}")
        wavs.append(wav)

    if not wavs:
        raise RuntimeError("EDGE_TTS_NO_SPEECH_CHUNKS")
    concat = work / "edge_chunks.txt"
    concat.write_text(
        "".join("file '" + str(path).replace("'", "'\\''") + "'\n" for path in wavs),
        encoding="utf-8",
    )
    output = work / "speech.wav"
    _run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat",
        "-safe", "0", "-i", str(concat), "-ar", "44100", "-ac", "1",
        "-c:a", "pcm_s16le", str(output),
    ], timeout=240)
    if not output.is_file() or output.stat().st_size <= 44:
        raise RuntimeError("EDGE_TTS_FINAL_AUDIO_INVALID")
    return output
