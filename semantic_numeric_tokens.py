"""Number token normalization for script-to-scene integrity checks.

Scene segmentation can remove punctuation from prose. When that turns a
source-backed decimal such as 2,10 into two adjacent tokens ("2 10"), this
module rejoins the pair only when the exact decimal is independently present
in the verified script or factual source.
"""
from __future__ import annotations

import re


def _canonical_number(token: object) -> str:
    value = str(token or "").strip()
    if not value:
        return ""
    if re.fullmatch(r"\d{1,3}(?:[., \t\u00a0]\d{3})+", value):
        return re.sub(r"[., \t\u00a0]", "", value)
    return value.replace(",", ".")


def numeric_tokens(text: object) -> set[str]:
    value = str(text or "")
    grouped_spaces = r"\d{1,3}(?:[ \t\u00a0]\d{3})+"
    grouped_punctuation = r"\d+(?:[.,]\d+)*"
    raw_tokens = re.findall(
        rf"\b(?:{grouped_spaces}|{grouped_punctuation})\b",
        value,
    )
    return {_canonical_number(token) for token in raw_tokens if token}


def scene_numeric_tokens(
    text: object,
    supported_numbers: set[str],
) -> set[str]:
    """Read scene numbers, recovering only verified decimals split by whitespace.

    A pair like "2 10" is treated as "2.10" only if "2.10" already
    appears in the script or factual source. Other numbers remain untouched.
    """
    value = str(text or "")
    decimal_pair = re.compile(r"(?<![\w\d])(\d{1,3})[ \t\u00a0]+(\d{1,2})(?![\w\d])")
    replacements: list[tuple[int, int, str]] = []
    for match in decimal_pair.finditer(value):
        joined = _canonical_number(f"{match.group(1)}.{match.group(2)}")
        if joined in supported_numbers:
            replacements.append((match.start(), match.end(), joined))

    for start, end, replacement in reversed(replacements):
        value = value[:start] + replacement + value[end:]
    return numeric_tokens(value)


__all__ = ["numeric_tokens", "scene_numeric_tokens"]
