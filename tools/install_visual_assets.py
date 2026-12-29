#!/usr/bin/env python3
"""Install small, licensed visual assets; no ML runtime or map dataset is installed here."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).expanduser().resolve()
FONT_DIR = Path(os.getenv("SAP_FONT_INSTALL_DIR", Path.home() / ".local" / "share" / "fonts" / "ShortAutoPro"))
TWEMOJI_DIR = BASE / "assets" / "twemoji"

FONTS = {
    "Montserrat[wght].ttf": (
        "https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/OFL.txt",
        "Montserrat-OFL.txt",
    ),
    "Poppins-Regular.ttf": (
        "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/OFL.txt",
        "Poppins-OFL.txt",
    ),
    "Poppins-Bold.ttf": (
        "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Bold.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/OFL.txt",
        "Poppins-OFL.txt",
    ),
}
EMOJI_CODES = ("1f4a1", "1f50d", "1f4cd", "26a1", "2728", "27a1")


def _download(url: str, destination: Path, *, max_bytes: int = 12 * 1024 * 1024) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "ShortAutoPro/1.0 visual-assets"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(max_bytes + 1)
    if not data or len(data) > max_bytes:
        raise RuntimeError(f"download vazio ou acima do limite: {url}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, destination)
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def install_fonts() -> int:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    installed = 0
    for filename, (font_url, license_url, license_filename) in FONTS.items():
        target = FONT_DIR / filename
        if not target.is_file() or target.stat().st_size < 30_000:
            _download(font_url, target)
        with target.open("rb") as handle:
            magic = handle.read(4)
        if magic not in {b"\x00\x01\x00\x00", b"OTTO", b"true"}:
            target.unlink(missing_ok=True)
            raise RuntimeError(f"arquivo de fonte inválido: {filename}")
        license_path = FONT_DIR / license_filename
        if not license_path.is_file():
            _download(license_url, license_path, max_bytes=128 * 1024)
        installed += 1
        print(f"FONT_OK: {filename}")
    fc_cache = shutil.which("fc-cache")
    if fc_cache:
        try:
            result = subprocess.run(
                [fc_cache, "-f", str(FONT_DIR)],
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            print("AVISO: fc-cache falhou; o fallback do sistema continuará disponível.")
        else:
            if result.returncode != 0:
                print("AVISO: fc-cache falhou; o fallback do sistema continuará disponível.")
    else:
        print("AVISO: fontconfig/fc-cache não instalado; FFmpeg poderá usar fonte fallback.")
    return installed


def install_twemoji() -> int:
    TWEMOJI_DIR.mkdir(parents=True, exist_ok=True)
    installed = 0
    for code in EMOJI_CODES:
        target = TWEMOJI_DIR / f"{code}.png"
        if not target.is_file() or target.stat().st_size < 100:
            _download(
                f"https://raw.githubusercontent.com/twitter/twemoji/master/assets/72x72/{code}.png",
                target,
                max_bytes=256 * 1024,
            )
        with target.open("rb") as handle:
            if handle.read(8) != b"\x89PNG\r\n\x1a\n":
                target.unlink(missing_ok=True)
                raise RuntimeError(f"Twemoji PNG inválido: {code}")
        installed += 1
        print(f"TWEMOJI_OK: {code}")
    notice = TWEMOJI_DIR / "ATTRIBUTION.txt"
    notice.write_text(
        "Twemoji graphics by Twitter, Inc. and contributors.\n"
        "Graphics are licensed under Creative Commons Attribution 4.0 International.\n"
        "https://creativecommons.org/licenses/by/4.0/\n"
        "Source: https://github.com/twitter/twemoji\n",
        encoding="utf-8",
    )
    return installed


def install_lucide_fallbacks() -> int:
    script = BASE / "tools" / "render_lucide_icons.py"
    if not script.is_file():
        raise RuntimeError(f"gerador de ícones ausente: {script}")
    result = subprocess.run(
        [sys.executable, str(script), "--output", str(BASE / "assets" / "lucide")],
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gerador Lucide fallback retornou {result.returncode}")
    return 5


def main() -> int:
    parser = argparse.ArgumentParser(description="Instala fontes, ícones e emojis leves para o ShortAutoPro.")
    parser.add_argument("--fonts", action="store_true", help="Instala Montserrat e Poppins (SIL OFL 1.1).")
    parser.add_argument("--twemoji", action="store_true", help="Instala um pequeno conjunto Twemoji local.")
    parser.add_argument("--icons", action="store_true", help="Gera ícones Lucide-style leves para FFmpeg/Termux.")
    parser.add_argument("--all", action="store_true", help="Instala fontes, ícones e emojis.")
    args = parser.parse_args()
    if not (args.fonts or args.twemoji or args.icons or args.all):
        args.all = True
    try:
        fonts = install_fonts() if args.fonts or args.all else 0
        emoji = install_twemoji() if args.twemoji or args.all else 0
        icons = install_lucide_fallbacks() if args.icons or args.all else 0
    except Exception as exc:
        print(f"VISUAL_ASSET_INSTALL_FAILED: {type(exc).__name__}: {exc}")
        return 1
    print(f"VISUAL_ASSETS_INSTALLED: fonts={fonts} twemoji={emoji} lucide_fallbacks={icons}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
