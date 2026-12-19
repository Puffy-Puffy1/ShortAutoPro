#!/usr/bin/env python3
"""Create the ignored per-device config.sh from the safe tracked template."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def ensure_local_config(base: str | Path) -> bool:
    """Create config.sh once, with private permissions, without replacing user data.

    Returns True when a new file was created and False when an existing regular
    config file was preserved. Missing templates and non-file targets fail closed.
    """
    root = Path(base).expanduser().resolve()
    template = root / "config.example.sh"
    target = root / "config.sh"

    if target.exists():
        if not target.is_file():
            raise RuntimeError(f"config.sh exists but is not a regular file: {target}")
        return False
    if target.is_symlink():
        raise RuntimeError(f"config.sh is a dangling symlink: {target}")
    if not template.is_file():
        raise FileNotFoundError(f"safe config template not found: {template}")

    content = template.read_bytes()
    if not content.strip():
        raise ValueError(f"config template is empty: {template}")

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(target, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if fd >= 0:
            os.close(fd)
        target.unlink(missing_ok=True)
        raise
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        default=os.getenv("SHORTAUTOPRO_BASE", str(Path.home() / "ShortAutoPro")),
        help="ShortAutoPro repository directory",
    )
    args = parser.parse_args()
    try:
        created = ensure_local_config(args.base)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"LOCAL_CONFIG=ERROR {type(exc).__name__}: {exc}")
        return 1

    if created:
        print("LOCAL_CONFIG=CREATED config.sh was copied from config.example.sh (mode 600).")
        print("Add local API keys only to config.sh; never commit that ignored file.")
    else:
        print("LOCAL_CONFIG=PRESERVED existing config.sh was not modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
