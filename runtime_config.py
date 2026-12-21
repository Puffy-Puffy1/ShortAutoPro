#!/usr/bin/env python3
"""Small, shared runtime configuration parsers for ShortAutoPro.

Environment values are user-editable on Termux. These helpers keep malformed
values from crashing production while enforcing explicit operational bounds.
"""

from __future__ import annotations

import math
import os
import re
from datetime import date


_SHORT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


def validate_short_id(value: object) -> str:
    """Validate an artifact ID before it is used in file or directory names."""
    sid = str(value or "").strip()
    if not _SHORT_ID_PATTERN.fullmatch(sid):
        raise ValueError("SHORT_ID deve conter 1-80 caracteres: letras, números, _ ou -")
    return sid


def env_short_id(name: str = "SHORT_ID", default: str | None = None) -> str:
    """Read and validate a production ID, failing before any artifact path is built."""
    value = os.getenv(name)
    if value is None:
        value = default if default is not None else date.today().isoformat()
    try:
        return validate_short_id(value)
    except ValueError as exc:
        raise SystemExit(f"{name}_INVALID={exc}") from exc


def env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)) or default)
    except (TypeError, ValueError, OverflowError):
        value = default
    return max(low, min(high, value))


def env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.getenv(name, str(default)) or default)
    except (TypeError, ValueError, OverflowError):
        value = default
    if not math.isfinite(value):
        value = default
    return max(low, min(high, value))
