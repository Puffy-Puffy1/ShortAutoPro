#!/usr/bin/env bash
# ShortAutoPro per-device configuration template.
# The installer copies this file to config.sh only when config.sh is missing.
# config.sh is ignored by Git. Keep real credentials and device-specific paths there.
#
# This template intentionally contains comments only, so it never overwrites
# environment variables or inserts placeholder credentials.

# Optional cloud services (leave commented until you have your own keys):
# export GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
# export PEXELS_API_KEY="YOUR_PEXELS_API_KEY"
# export PIXABAY_API_KEY="YOUR_PIXABAY_API_KEY"
# export COVERR_API_KEY="YOUR_COVERR_API_KEY"

# Optional renderer selection. "auto" chooses FFmpeg on Termux/Android.
# export SAP_RENDER_V2_BACKEND="auto"

# Optional build parallelism for Whisper.cpp (1-4; default is 2).
# export SAP_BUILD_JOBS="2"

# Lightweight creative finishing (small files, FFmpeg-native; defaults shown):
# export SAP_COLOR_LUT="cinematic_soft"   # .cube under assets/luts; use "none" to disable
# export SAP_STUDIO_FONT="Montserrat"     # Montserrat | Poppins
# export SAP_MAP_OVERLAYS="auto"          # auto | 0

# Optional Twemoji/Lucide overlays are bundled or installed by termux_setup.sh.
# Optional CC0 effects: manually download a CC0 sound and use tools/import_cc0_sfx.py.
# Do not use the Freesound API for a commercial workflow without separate permission.

# Optional online neural voice (Piper remains the default/offline engine).
# export SAP_TTS_ENGINE="piper"  # piper | edge | kokoro | recorded | auto
# export SAP_EDGE_TTS_VOICE="pt-BR-FranciscaNeural"
# export SAP_EDGE_TTS_RATE="+0%"
# export SAP_EDGE_TTS_PITCH="+0Hz"
# Optional Kokoro pt-BR (large first install/model load):
# export SAP_KOKORO_VOICE="pf_dora"  # pf_dora | pm_alex | pm_santa
# export SAP_KOKORO_DEVICE="cpu"
# export SAP_KOKORO_MIN_FREE_MB="1800"
# Optional user-recorded narration (only then use DeepFilterNet):
# export SAP_RECORDED_VOICE_PATH="$HOME/storage/shared/Music/narration.wav"
# export SAP_AUDIO_DENOISE="off"      # off | deepfilternet
# Optional heavy visual processors (off by default):
# export SAP_REMBG="0"
# export SAP_REALESRGAN="0"
# export SAP_REALESRGAN_BIN="$HOME/bin/realesrgan-ncnn-vulkan"
# export SAP_REALESRGAN_SCALE="2"     # 2 | 3 | 4
# export SAP_REALESRGAN_TILE="256"
# export SAP_OPTIONAL_VISION_MIN_FREE_MB="1400"

# HyperFrames is experimental and not wired into Render V2 yet. Do not enable it.
