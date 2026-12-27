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

# Optional online neural voice (Piper remains the default/offline engine).
# export SAP_TTS_ENGINE="piper"  # piper | edge | auto
# export SAP_EDGE_TTS_VOICE="pt-BR-FranciscaNeural"
# export SAP_EDGE_TTS_RATE="+0%"
# export SAP_EDGE_TTS_PITCH="+0Hz"

# Optional desktop/server renderer; not supported on Android/Termux.
# export SAP_RENDER_V2_BACKEND="hyperframes"
