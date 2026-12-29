#!/usr/bin/env python3
"""Lightweight Natural Earth country-map cards, rendered with Python stdlib only."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import tempfile
import urllib.request
import zlib
from pathlib import Path
from typing import Any

NATURAL_EARTH_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    "master/geojson/ne_110m_admin_0_countries.geojson"
)
NATURAL_EARTH_ATTRIBUTION = "Made with Natural Earth."
MAX_GEOJSON_BYTES = 12 * 1024 * 1024
WIDTH, HEIGHT = 480, 250
CITY_COUNTRIES = {
    "rio de janeiro": "Brazil", "sao paulo": "Brazil", "brasilia": "Brazil",
    "imperatriz": "Brazil", "new york": "United States of America",
    "washington": "United States of America", "los angeles": "United States of America",
    "london": "United Kingdom", "paris": "France", "rome": "Italy",
    "berlin": "Germany", "moscow": "Russia", "kyiv": "Ukraine",
    "beijing": "China", "tokyo": "Japan", "seoul": "South Korea",
    "cairo": "Egypt", "jerusalem": "Israel", "gaza": "Palestine",
    "tehran": "Iran", "baghdad": "Iraq", "istanbul": "Turkey",
    "athens": "Greece", "lisbon": "Portugal", "madrid": "Spain",
    "sydney": "Australia", "canberra": "Australia", "mexico city": "Mexico",
    "havana": "Cuba", "buenos aires": "Argentina", "santiago": "Chile",
    "lima": "Peru", "bogota": "Colombia", "caracas": "Venezuela",
}
ALIASES = {
    "brasil": "Brazil", "brazil": "Brazil", "estados unidos": "United States of America",
    "usa": "United States of America", "u s a": "United States of America",
    "eua": "United States of America", "uk": "United Kingdom",
    "reino unido": "United Kingdom", "inglaterra": "United Kingdom",
    "russia": "Russia", "russia federation": "Russia", "coreia do sul": "South Korea",
    "south korea": "South Korea", "republic of korea": "South Korea",
    "republica democratica do congo": "Democratic Republic of the Congo",
    "dr congo": "Democratic Republic of the Congo",
}


def _normal(value: Any) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).split())


def _country_from_scene(scene: dict[str, Any], features: list[dict[str, Any]]) -> dict[str, Any] | None:
    haystack = " | ".join(str(scene.get(key) or "") for key in (
        "location", "country", "region", "query", "main_subject", "segment", "environment"
    ))
    normalized = _normal(haystack)
    by_name: dict[str, dict[str, Any]] = {}
    for feature in features:
        props = feature.get("properties") or {}
        for field in ("ADMIN", "NAME", "NAME_EN", "SOVEREIGNT"):
            name = str(props.get(field) or "").strip()
            if name:
                by_name[_normal(name)] = feature
    for alias, target in ALIASES.items():
        if alias in normalized and _normal(target) in by_name:
            return by_name[_normal(target)]
    for city, target in CITY_COUNTRIES.items():
        if city in normalized and _normal(target) in by_name:
            return by_name[_normal(target)]
    # Match longer country names first, reducing ambiguous substring matches.
    for name in sorted(by_name, key=len, reverse=True):
        if len(name) >= 4 and name in normalized:
            return by_name[name]
    return None


def _fetch_geojson(cache_path: Path) -> dict[str, Any]:
    if cache_path.is_file() and cache_path.stat().st_size > 1024:
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data.get("features"), list) and data["features"]:
                return data
        except (OSError, ValueError, AttributeError):
            pass
    request = urllib.request.Request(
        NATURAL_EARTH_URL,
        headers={"User-Agent": "ShortAutoPro/1.0 (Natural Earth map overlay)"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read(MAX_GEOJSON_BYTES + 1)
    if not raw or len(raw) > MAX_GEOJSON_BYTES:
        raise RuntimeError("Natural Earth GeoJSON ausente ou excede o limite de tamanho")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data.get("features"), list) or not data["features"]:
        raise RuntimeError("Natural Earth GeoJSON não contém features")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".natural-earth.", suffix=".tmp", dir=str(cache_path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, cache_path)
    finally:
        try:
            Path(name).unlink(missing_ok=True)
        except OSError:
            pass
    return data


def _project(point: list[float]) -> tuple[float, float]:
    lon = max(-180.0, min(180.0, float(point[0])))
    lat = max(-85.0, min(85.0, float(point[1])))
    return (12 + (lon + 180.0) / 360.0 * (WIDTH - 24),
            10 + (85.0 - lat) / 170.0 * (HEIGHT - 20))


def _fill_ring(pixels: bytearray, ring: list[list[float]], color: tuple[int, int, int]) -> None:
    if len(ring) < 4:
        return
    points = [_project(p) for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
    if len(points) < 3:
        return
    min_y = max(0, int(math.floor(min(p[1] for p in points))))
    max_y = min(HEIGHT - 1, int(math.ceil(max(p[1] for p in points))))
    for y in range(min_y, max_y + 1):
        scan = y + 0.5
        crossings = []
        for index, (x1, y1) in enumerate(points):
            x2, y2 = points[(index + 1) % len(points)]
            if (y1 <= scan < y2) or (y2 <= scan < y1):
                crossings.append(x1 + (scan - y1) * (x2 - x1) / (y2 - y1))
        crossings.sort()
        for index in range(0, len(crossings) - 1, 2):
            left = max(0, int(math.ceil(crossings[index])))
            right = min(WIDTH - 1, int(math.floor(crossings[index + 1])))
            if right < left:
                continue
            start = (y * WIDTH + left) * 3
            end = (y * WIDTH + right + 1) * 3
            pixels[start:end] = bytes(color) * (right - left + 1)


def _draw_line(pixels: bytearray, a: tuple[float, float], b: tuple[float, float],
               color: tuple[int, int, int]) -> None:
    x0, y0 = (int(round(a[0])), int(round(a[1])))
    x1, y1 = (int(round(b[0])), int(round(b[1])))
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    error = dx - dy
    while True:
        if 0 <= x0 < WIDTH and 0 <= y0 < HEIGHT:
            offset = (y0 * WIDTH + x0) * 3
            pixels[offset:offset + 3] = bytes(color)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * error
        if e2 > -dy:
            error -= dy
            x0 += sx
        if e2 < dx:
            error += dx
            y0 += sy


def _draw_ring_outline(pixels: bytearray, ring: list[list[float]],
                       color: tuple[int, int, int]) -> None:
    points = [_project(p) for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
    for index in range(len(points) - 1):
        _draw_line(pixels, points[index], points[index + 1], color)


def _polygon_rings(geometry: dict[str, Any]) -> list[list[list[float]]]:
    kind = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if kind == "Polygon":
        return [ring for ring in coords if isinstance(ring, list)]
    if kind == "MultiPolygon":
        return [ring for poly in coords if isinstance(poly, list)
                for ring in poly if isinstance(ring, list)]
    return []


def _write_png(path: Path, pixels: bytearray) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    rows = b"".join(b"\x00" + bytes(pixels[y * WIDTH * 3:(y + 1) * WIDTH * 3])
                    for y in range(HEIGHT))
    payload = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">2I5B", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(rows, 7))
               + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def render_country_map(scene: dict[str, Any], output: Path, *,
                       base_dir: Path | None = None) -> dict[str, Any] | None:
    """Render a 480x250 highlighted-country map only when a country is grounded."""
    if os.getenv("SAP_MAP_OVERLAYS", "auto").strip().lower() in {"0", "false", "off", "none"}:
        return None
    haystack = _normal(" | ".join(
        str(scene.get(key) or "") for key in (
            "location", "country", "region", "query", "main_subject", "segment", "environment"
        )
    ))
    known_place_terms = tuple(ALIASES) + tuple(CITY_COUNTRIES)
    if not any(term in haystack for term in known_place_terms):
        return None
    base = (base_dir or Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro"))).resolve()
    cache = base / "cache" / "natural-earth" / "ne_110m_admin_0_countries.geojson"
    try:
        geo = _fetch_geojson(cache)
        features = geo["features"]
        target = _country_from_scene(scene, features)
        if not target:
            return None
        target_name = str((target.get("properties") or {}).get("ADMIN")
                          or (target.get("properties") or {}).get("NAME") or "Selected region")
        geo_sha = __import__("hashlib").sha256(cache.read_bytes()).hexdigest()
        slug = re.sub(r"[^a-z0-9]+", "-", _normal(target_name)).strip("-") or "region"
        rendered_cache = base / "cache" / "natural-earth" / "maps" / f"{slug}_{geo_sha[:12]}.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        if rendered_cache.is_file() and rendered_cache.stat().st_size > 1000:
            shutil.copy2(rendered_cache, output)
            return {
                "path": str(output), "country": target_name,
                "source": "Natural Earth 1:110m",
                "attribution": NATURAL_EARTH_ATTRIBUTION,
                "source_url": NATURAL_EARTH_URL,
                "cache_sha256": geo_sha,
                "render_cache_hit": True,
            }
        pixels = bytearray([10, 22, 40] * (WIDTH * HEIGHT))
        for feature in features:
            geometry = feature.get("geometry") or {}
            selected = feature is target
            fill = (207, 157, 65) if selected else (48, 68, 88)
            edge = (244, 205, 126) if selected else (104, 126, 146)
            rings = _polygon_rings(geometry)
            for ring in rings:
                _fill_ring(pixels, ring, fill)
            for ring in rings:
                _draw_ring_outline(pixels, ring, edge)
        props = target.get("properties") or {}
        try:
            lon, lat = float(props.get("LABEL_X")), float(props.get("LABEL_Y"))
        except (TypeError, ValueError):
            ring = next(iter(_polygon_rings(target.get("geometry") or {})), [])
            coords = [p for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
            lon = sum(float(p[0]) for p in coords) / len(coords) if coords else 0
            lat = sum(float(p[1]) for p in coords) / len(coords) if coords else 0
        x, y = (int(round(v)) for v in _project([lon, lat]))
        for radius in range(0, 6):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if dx * dx + dy * dy <= radius * radius:
                        xx, yy = x + dx, y + dy
                        if 0 <= xx < WIDTH and 0 <= yy < HEIGHT:
                            offset = (yy * WIDTH + xx) * 3
                            pixels[offset:offset + 3] = bytes((255, 241, 190))
        _write_png(output, pixels)
        rendered_cache.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(output, rendered_cache)
        return {
            "path": str(output),
            "country": target_name,
            "source": "Natural Earth 1:110m",
            "attribution": NATURAL_EARTH_ATTRIBUTION,
            "source_url": NATURAL_EARTH_URL,
            "cache_sha256": geo_sha,
            "render_cache_hit": False,
        }
    except Exception as exc:
        print(f"MAP_OVERLAY_SKIPPED: {type(exc).__name__}: {str(exc)[:180]}")
        return None


__all__ = ["render_country_map", "NATURAL_EARTH_URL", "NATURAL_EARTH_ATTRIBUTION"]
