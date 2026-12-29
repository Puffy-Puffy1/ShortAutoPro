#!/usr/bin/env python3
"""Explicit opt-in installer for the heavier optional ML processors."""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys


def _pip(*packages: str) -> None:
    command = [sys.executable, "-m", "pip", "install", *packages]
    result = subprocess.run(command, check=False)
    if result.returncode:
        raise RuntimeError(f"pip falhou ({result.returncode}): {' '.join(packages)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Instala apenas o processador de IA que você selecionar.")
    parser.add_argument("--kokoro", action="store_true", help="Kokoro TTS 82M, português brasileiro, execução local.")
    parser.add_argument("--rembg", action="store_true", help="rembg CPU para recorte de pessoas/objetos.")
    parser.add_argument("--deepfilternet", action="store_true", help="DeepFilterNet para áudio gravado.")
    parser.add_argument("--realesrgan", action="store_true", help="Verifica/configura a build externa Real-ESRGAN.")
    args = parser.parse_args()
    selected = any((args.kokoro, args.rembg, args.deepfilternet, args.realesrgan))
    if not selected:
        parser.print_help()
        return 2
    try:
        if args.kokoro:
            _pip("kokoro>=0.9.2", "soundfile")
            print("KOKORO_INSTALL: Python package instalado; o modelo pt-BR será descarregado na primeira execução.")
        if args.rembg:
            _pip("rembg[cpu]")
            print("REMBG_INSTALL: CPU backend instalado; o modelo é descarregado no primeiro recorte.")
        if args.deepfilternet:
            if importlib.util.find_spec("torch") is None:
                raise RuntimeError(
                    "DeepFilterNet requer PyTorch CPU/CUDA instalado primeiro. "
                    "Escolha a wheel compatível com seu sistema em https://pytorch.org/get-started/locally/."
                )
            _pip("deepfilternet")
            print("DEEPFILTERNET_INSTALL: pronto para áudio gravado; não será aplicado à voz gerada por padrão.")
        if args.realesrgan:
            binary = os.getenv("SAP_REALESRGAN_BIN", "").strip()
            if not binary:
                print(
                    "REALESRGAN_SETUP_REQUIRED: instale uma build compatível "
                    "realesrgan-ncnn-vulkan e defina SAP_REALESRGAN_BIN. "
                    "O runtime não instala PyTorch nem descarrega pesos grandes automaticamente."
                )
            else:
                print(f"REALESRGAN_CONFIGURED: {binary}")
    except Exception as exc:
        print(f"OPTIONAL_PROCESSOR_INSTALL_FAILED: {type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
