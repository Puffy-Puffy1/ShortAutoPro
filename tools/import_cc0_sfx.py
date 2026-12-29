#!/usr/bin/env python3
"""Import a manually downloaded Freesound sound only after its CC0 licence is checked."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__import__("os").getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).expanduser().resolve()
ROOT = BASE / "assets" / "sfx"
VALID_TYPES = {"hit_soft", "riser_hit", "subtle_tick", "resolve_soft"}
VALID_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a"}


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Importar SFX local do Freesound com licença CC0.")
    parser.add_argument("--file", required=True)
    parser.add_argument("--type", required=True, choices=sorted(VALID_TYPES))
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--creator", required=True)
    parser.add_argument("--license", required=True, choices=("CC0-1.0", "CC0"))
    args = parser.parse_args()
    source = Path(args.file).expanduser().resolve()
    parsed = urlparse(args.source_url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in {"freesound.org", "www.freesound.org"}:
        raise SystemExit("A origem precisa ser uma URL HTTPS de uma página Freesound.")
    if not source.is_file() or source.suffix.lower() not in VALID_EXT or source.stat().st_size < 1000:
        raise SystemExit("Arquivo de áudio ausente, pequeno demais ou formato não suportado.")
    ROOT.mkdir(parents=True, exist_ok=True)
    destination = ROOT / f"{args.type}{source.suffix.lower()}"
    shutil.copy2(source, destination)
    entry = {
        "type": args.type,
        "file": destination.name,
        "license": "CC0-1.0",
        "source_url": args.source_url,
        "creator": args.creator.strip(),
        "sha256": digest(destination),
    }
    manifest_path = ROOT / "manifest.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit(f"Manifesto SFX inválido: {exc}")
    else:
        data = {"schema": "shortautopro-sfx-library-v1", "sounds": []}
    if not isinstance(data.get("sounds"), list):
        raise SystemExit("Manifesto SFX sem lista sounds.")
    data["sounds"] = [s for s in data["sounds"] if not isinstance(s, dict) or s.get("type") != args.type]
    data["sounds"].append(entry)
    temp = manifest_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(manifest_path)
    print(f"SFX_CC0_IMPORTED: {args.type} | {destination} | sha256={entry['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
