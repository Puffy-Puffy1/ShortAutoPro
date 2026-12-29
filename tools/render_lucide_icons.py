#!/usr/bin/env python3
"""Rasterize compact Lucide-style line icons as transparent PNG using stdlib only."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 64
STROKE = (245, 197, 66, 255)
ICONS = ("map-pin", "search", "lightbulb", "zap", "arrow-right")


def _stamp(pixels: bytearray, x: int, y: int, radius: int, color: tuple[int, int, int, int]) -> None:
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy > radius * radius + 1:
                continue
            px, py = x + dx, y + dy
            if 0 <= px < SIZE and 0 <= py < SIZE:
                offset = (py * SIZE + px) * 4
                pixels[offset:offset + 4] = bytes(color)


def line(pixels: bytearray, a: tuple[float, float], b: tuple[float, float], *,
         width: int = 3, color: tuple[int, int, int, int] = STROKE) -> None:
    x0, y0 = (int(round(a[0])), int(round(a[1])))
    x1, y1 = (int(round(b[0])), int(round(b[1])))
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    error = dx - dy
    radius = max(1, width // 2)
    while True:
        _stamp(pixels, x0, y0, radius, color)
        if x0 == x1 and y0 == y1:
            break
        twice = 2 * error
        if twice > -dy:
            error -= dy
            x0 += sx
        if twice < dx:
            error += dx
            y0 += sy


def polyline(pixels: bytearray, points: list[tuple[float, float]], *, close: bool = False) -> None:
    for index in range(len(points) - 1):
        line(pixels, points[index], points[index + 1])
    if close and len(points) > 2:
        line(pixels, points[-1], points[0])


def circle(pixels: bytearray, center: tuple[float, float], radius: float) -> None:
    points = [
        (center[0] + math.cos(index * math.tau / 64) * radius,
         center[1] + math.sin(index * math.tau / 64) * radius)
        for index in range(65)
    ]
    polyline(pixels, points)


def _chunk(name: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + name + data
            + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF))


def write_png(path: Path, pixels: bytearray) -> None:
    rows = b"".join(
        b"\x00" + bytes(pixels[y * SIZE * 4:(y + 1) * SIZE * 4])
        for y in range(SIZE)
    )
    data = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(rows, 7))
        + _chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def render_icon(name: str, path: Path) -> None:
    pixels = bytearray(SIZE * SIZE * 4)
    if name == "map-pin":
        circle(pixels, (32, 23), 11)
        polyline(pixels, [(22, 30), (32, 52), (42, 30)])
        circle(pixels, (32, 23), 3)
    elif name == "search":
        circle(pixels, (27, 26), 15)
        line(pixels, (38, 38), (53, 53))
    elif name == "lightbulb":
        circle(pixels, (32, 25), 15)
        line(pixels, (22, 39), (42, 39))
        line(pixels, (24, 44), (40, 44))
        line(pixels, (27, 49), (37, 49))
        line(pixels, (32, 4), (32, 1))
        line(pixels, (10, 12), (6, 8))
        line(pixels, (54, 12), (58, 8))
    elif name == "zap":
        polyline(pixels, [(36, 3), (15, 35), (29, 35), (24, 61), (50, 24), (35, 24)], close=True)
    elif name == "arrow-right":
        line(pixels, (7, 32), (55, 32))
        line(pixels, (39, 16), (55, 32))
        line(pixels, (39, 48), (55, 32))
    else:
        raise ValueError(f"Ícone não suportado: {name}")
    write_png(path, pixels)


def render_all(directory: Path) -> int:
    for name in ICONS:
        render_icon(name, directory / f"{name}.png")
    notice = directory / "ATTRIBUTION.txt"
    notice.write_text(
        "ShortAutoPro native line-icon fallbacks for Android/FFmpeg.\n"
        "Desktop rendering uses the official lucide-react components.\n"
        "Icon names follow the Lucide icon vocabulary; PNG geometry in this folder is an original lightweight fallback.\n",
        encoding="utf-8",
    )
    return len(ICONS)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Create local transparent icons for FFmpeg rendering.")
    parser.add_argument("--output", default=str(Path(__file__).resolve().parents[1] / "assets" / "lucide"))
    args = parser.parse_args()
    print(f"LUCIDE_FALLBACKS: {render_all(Path(args.output))}")
