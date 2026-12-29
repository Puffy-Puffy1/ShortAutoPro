#!/usr/bin/env python3
"""Import a manually downloaded Freesound sound only after its CC0 licence is checked."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).expanduser().resolve()
ROOT = BASE / "assets" / "sfx"
VALID_TYPES = {"hit_soft", "riser_hit", "subtle_tick", "resolve_soft"}
VALID_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a"}


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _load_manifest(path: Path) -> dict:
    if not path.is_file():
        return {"schema": "shortautopro-sfx-library-v1", "sounds": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise SystemExit(f"Manifesto SFX inválido: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sounds"), list):
        raise SystemExit("Manifesto SFX inválido: esperado objeto JSON com lista sounds.")
    data.setdefault("schema", "shortautopro-sfx-library-v1")
    return data


def _atomic_copy(source: Path, destination: Path) -> bool:
    """Publish a new immutable asset without replacing an existing destination.

    Returns True when this call created the destination and False when another
    import had already published it. The temporary file is in the same directory
    so the hard-link operation is atomic on the target filesystem.
    """
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.stem}.", suffix=destination.suffix + ".tmp",
        dir=str(destination.parent),
    )
    os.close(fd)
    try:
        shutil.copy2(source, temp_name)
        try:
            os.link(temp_name, destination)
            return True
        except FileExistsError:
            return False
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_json(path: Path, data: dict) -> None:
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Importar SFX local do Freesound com licença CC0.")
    parser.add_argument("--file", required=True)
    parser.add_argument("--type", required=True, choices=sorted(VALID_TYPES))
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--creator", required=True)
    parser.add_argument("--license", required=True, choices=("CC0-1.0", "CC0"))
    args = parser.parse_args()

    creator = args.creator.strip()
    if not creator:
        raise SystemExit("Informe o criador do áudio para preservar a proveniência.")
    parsed = urlparse(args.source_url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in {"freesound.org", "www.freesound.org"}:
        raise SystemExit("A origem precisa ser uma URL HTTPS de uma página Freesound.")

    source = Path(args.file).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in VALID_EXT or source.stat().st_size < 1000:
        raise SystemExit("Arquivo de áudio ausente, pequeno demais ou formato não suportado.")

    manifest_path = ROOT / "manifest.json"
    data = _load_manifest(manifest_path)
    data["sounds"] = [
        item for item in data["sounds"]
        if not isinstance(item, dict) or item.get("type") != args.type
    ]

    ROOT.mkdir(parents=True, exist_ok=True)
    source_sha = digest(source)
    destination = ROOT / f"{args.type}_{source_sha[:12]}{source.suffix.lower()}"
    created_destination = _atomic_copy(source, destination)
    if not created_destination and digest(destination) != source_sha:
        raise SystemExit(
            "Conflito de hash no nome do arquivo SFX; nenhum arquivo existente foi alterado."
        )
    entry = {
        "type": args.type,
        "file": destination.name,
        "license": "CC0-1.0",
        "source_url": args.source_url,
        "creator": creator,
        "sha256": source_sha,
    }
    data["sounds"].append(entry)
    try:
        _atomic_json(manifest_path, data)
    except Exception:
        # Never remove an asset that predated this import: the previous manifest
        # may still reference it (including when the exact same sound is reimported).
        if created_destination:
            destination.unlink(missing_ok=True)
        raise
    print(f"SFX_CC0_IMPORTED: {args.type} | {destination} | sha256={entry['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
