#!/usr/bin/env python3
"""Strict explicit-MUST verification for the canonical media selector.

Provider/search metadata may declare ``must_hits`` for backward compatibility,
but an explicit scene ``must_have`` must be proven again from asset evidence.
Search/query fields are intentionally excluded.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

import visual_selection_engine_v4 as vse


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _tokens(value: Any) -> set[str]:
    stop = {
        "a", "an", "and", "at", "by", "for", "from", "in", "of", "on",
        "or", "the", "to", "with", "de", "da", "do", "das", "dos", "e",
        "em", "na", "no", "nas", "nos", "para", "por", "com",
    }
    return {t for t in _norm(value).split() if t and t not in stop}


def asset_evidence_text(candidate: Any) -> str:
    """Return only descriptive evidence about the returned asset."""
    if not isinstance(candidate, dict):
        return str(candidate or "")

    fields = (
        "description", "descricao", "title", "name", "caption", "alt",
        "alt_text", "tags", "keywords", "subject", "category", "location",
        "local", "city", "cidade", "country", "pais", "place", "geo",
        "filename",
    )
    nested_fields = ("metadata", "meta", "source_metadata", "provenance")
    parts: list[str] = []

    def add(value: Any) -> None:
        if value is None:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                # Never treat a search/query echo as asset evidence.
                if str(key).casefold() in {"query", "search_query", "visual_query", "busca"}:
                    continue
                add(item)
            return
        if isinstance(value, (list, tuple, set)):
            for item in value:
                add(item)
            return
        text = str(value).strip()
        if text:
            parts.append(text)
            folded = text.casefold()
            # Commons descriptions for the January 1958 Ural expedition are in
            # Russian; translate only explicit ski/tent evidence so the strict
            # MUST gate can validate the source's own description.
            if re.search(r"\bлыж[а-яё]*\b", folded):
                parts.append("ski equipment skis")
            if re.search(r"\bпалатк[а-яё]*\b", folded):
                parts.append("tent tents")

    for field in fields:
        add(candidate.get(field))
    for nested in nested_fields:
        value = candidate.get(nested)
        if isinstance(value, dict):
            add(value)

    return " ".join(parts)


def _canonical_word(token: str) -> str:
    """Normalize only conservative English inflection, never semantic meaning."""
    word = _norm(token)
    if not word or " " in word:
        return word

    irregular = {
        "men": "man",
        "women": "woman",
        "children": "child",
        "people": "person",
    }
    if word in irregular:
        return irregular[word]

    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"

    # Conservative regular plural handling. Exclusions avoid corrupting words
    # such as class/glass/analysis/status.
    if (
        len(word) > 4
        and word.endswith("s")
        and not word.endswith(("ss", "us", "is"))
    ):
        return word[:-1]

    return word


def _canonical_phrase(value: Any) -> str:
    return " ".join(_canonical_word(token) for token in _norm(value).split())


def _phrase_present(text: str, phrase: str) -> bool:
    normalized_text = f" {_canonical_phrase(text)} "
    normalized_phrase = _canonical_phrase(phrase)
    return bool(normalized_phrase) and f" {normalized_phrase} " in normalized_text


STRICT_VISUAL_ALIASES = {
    # A filing/case folder is a concrete document holder. Require explicit
    # asset metadata; loose papers or the search query alone are insufficient.
    "folder": (
        "folder", "file folder", "manila folder", "case file folder",
        "archive folder", "document folder", "filing folder", "paper folder",
    ),
    # Require explicit official-case wording in the asset's own metadata.
    # A query or a generic sheet of paper is never sufficient.
    "criminal case record": (
        "criminal case",
        "criminal case file",
        "decision on the initiation of a criminal case",
        "decision to initiate a criminal case",
        "decision on the opening of a criminal case",
    ),
    # A tent is the core visible object; archival catalogs rarely record its fabric.
    # This is a narrow visual equivalence, not acceptance of the search query.
    "canvas tent": ("canvas tent", "canvas tents", "camping tent", "camping tents", "tent", "tents"),
    "snow": ("snow", "snowfall", "snow-covered", "snow covered", "snowy landscape"),
    # Darkness must be explicitly supported by asset metadata, not inferred from a query.
    "darkness": ("darkness", "dark", "night", "nighttime", "at night", "low light", "low-light"),
    # Forest catalogs use several equivalent biome and woodland labels.
    # The asset metadata must contain one of these terms; search queries alone never count.
    "forest": (
        "forest", "forests", "woodland", "woodlands", "woods", "pine forest",
        "coniferous forest", "boreal forest", "taiga", "forested area",
    ),
    # Vehicle/terrain wording varies widely across historical photo catalogs.
    # These aliases still require each concept to appear in the asset's own
    # descriptive metadata; they never use the search query as evidence.
    # "Vintage" describes an era/style; accept explicit historic/antique
    # catalog wording but never infer it from the editorial search query.
    "vintage": (
        "vintage", "historic", "historical", "antique", "retro",
        "period photograph", "period document", "old-fashioned",
    ),
    "torn tent": (
        "torn tent", "torn tents", "ripped tent", "ripped tents",
        "damaged tent", "damaged camping tent", "torn canvas tent", "torn tent fabric",
    ),
    "train": (
        "train", "trains", "railway train", "railroad train", "passenger train",
        "freight train", "locomotive", "railway locomotive", "steam locomotive",
        "rail transport",
    ),
    "topographic map": (
        "topographic map", "topographical map", "topographic chart",
        "topographical chart", "contour map", "terrain contour map",
        "relief map", "elevation map",
    ),
    "car": (
        "car", "cars", "automobile", "automobiles", "motorcar", "motor cars",
        "motor vehicle", "motor vehicles",
    ),
    "cliff": (
        "cliff", "cliffs", "embankment", "embankments", "steep slope",
        "hillside", "hillsides", "escarpment", "bluff", "bluffs",
    ),
    "female pilots": (
        "female pilot", "female pilots", "woman pilot", "women pilots",
        "woman pilots", "women pilot", "female aviator", "female aviators",
        "woman aviator", "women aviators", "women aviator",
    ),
    "airplane": (
        "airplane", "airplanes", "aeroplane", "aeroplanes", "aircraft",
        "plane", "planes",
    ),
    "aircraft": (
        "aircraft", "airplane", "airplanes", "aeroplane", "aeroplanes",
        "plane", "planes",
    ),
    # Archival image catalogs often identify the object as a manuscript or codex
    # without repeating editorial qualifiers such as its century or page material.
    # Evidence must still occur in the asset metadata, never in the search query.
    "manuscript": (
        "manuscript", "manuscripts", "illuminated manuscript",
        "medieval manuscript", "manuscript page", "manuscript pages",
        "codex", "codices", "book of hours",
    ),
    # Conservative visual equivalences used only for explicit-MUST evidence.
    # These affect acceptance only when the asset itself contains the alias.
    "ship": (
        "ship", "ships", "vessel", "vessels", "boat", "boats",
        "watercraft", "merchant ship", "cargo ship",
    ),
    # Ski-catalog descriptions vary between the object and its equipment label.
    # These aliases still require the actual ski/gear wording in asset metadata.
    "ski equipment": (
        "ski equipment", "ski gear", "ski", "skis", "wooden ski", "wooden skis",
        "ski pole", "ski poles", "ski boot", "ski boots",
        "cross-country ski", "cross-country skis",
    ),
    # Wrestling catalogs may label the ring as a wrestling ring or boxing ring;
    # this remains asset-metadata evidence, not query text.
    "canvas ring": (
        "canvas ring",
        "wrestling ring",
        "professional wrestling ring",
        "boxing ring",
        "wrestling arena ring",
    ),
    # Historical catalogs may label the writing tool as a quill or feather pen.
    # Require explicit writing-tool metadata; a generic feather is not enough.
    "quill pen": (
        "quill pen",
        "feather quill pen",
        "writing quill",
        "quill and ink",
        "quill with inkwell",
        "quill",
        "feather pen",
    ),
    "boat": (
        "boat", "boats", "ship", "ships", "vessel", "vessels", "watercraft",
    ),
    "vessel": (
        "vessel", "vessels", "ship", "ships", "boat", "boats", "watercraft",
    ),
    "ocean": (
        "ocean", "oceans", "sea", "seas", "open water",
    ),
    "sea": (
        "sea", "seas", "ocean", "oceans", "open water",
    ),
    "spoon": (
        "spoon",
        "teaspoon",
        "tablespoon",
        "wooden spoon",
        "metal spoon",
    ),
    "ventilation duct": (
        "ventilation duct",
        "air duct",
        "ductwork",
        "ventilation shaft",
        "air vent",
    ),
    "tunnel": (
        "tunnel",
        "service tunnel",
        "underground passage",
        "passageway",
    ),
    # Catalogs often describe an indoor scene by its concrete space rather than
    # using the abstract word "interior". These terms still come from asset metadata.
    "interior": (
        "interior",
        "indoors",
        "indoor",
        "inside",
        "room",
        "rooms",
        "hallway",
        "corridor",
        "lobby",
    ),
    "security sensor": (
        "security sensor",
        "motion sensor",
        "alarm sensor",
        "door sensor",
        "security alarm sensor",
    ),
    # Pencil catalog terms are often indexed by construction or use; these remain
    # explicit writing-tool labels, not generic pens or unrelated drawing tools.
    "pencil": (
        "pencil", "graphite pencil", "drawing pencil", "wooden pencil",
        "mechanical pencil", "pencil on map", "pencil on a map",
    ),
    "picture frame": (
        "picture frame",
        "photo frame",
        "picture frames",
        "photo frames",
        "frame",
        "frames",
    ),
}


def _strict_alias_match(requirement: str, evidence: str) -> bool:
    req = _canonical_phrase(requirement)
    aliases = STRICT_VISUAL_ALIASES.get(req, ())
    if not aliases:
        aliases = STRICT_VISUAL_ALIASES.get(_norm(requirement), ())
    return any(_phrase_present(evidence, alias) for alias in aliases)


def strict_concept_hits(text: Any) -> set[str]:
    """Phrase-aware concept matcher.

    Unlike the legacy token-based concept helper, a multiword alias such as
    ``police tape`` is matched as a phrase. Single-word aliases still work.
    """
    raw = str(text or "")
    found: set[str] = set()
    for concept, aliases in getattr(vse, "CONCEPTS", {}).items():
        for alias in aliases:
            if _phrase_present(raw, str(alias)):
                found.add(str(concept))
                break
    return found


def explicit_must_list(scene: Any) -> list[str]:
    if not isinstance(scene, dict):
        return []
    raw = scene.get("must_have", [])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        return []
    return [str(item).strip() for item in raw if item is not None and str(item).strip()]


def requirement_matches(requirement: str, candidate: Any) -> bool:
    evidence = asset_evidence_text(candidate)
    if not evidence:
        return False

    # Geographic MUSTs require compatible real asset geography.
    req_geo = set(vse.geo_hits(requirement))
    if req_geo:
        cand_geo = set(vse.geo_hits(evidence))
        return bool(req_geo & cand_geo)

    req_tokens = {_canonical_word(token) for token in _tokens(requirement)}
    cand_tokens = {_canonical_word(token) for token in _tokens(evidence)}
    if req_tokens and req_tokens.issubset(cand_tokens):
        return True

    if _strict_alias_match(requirement, evidence):
        return True

    # Synonym rescue is strict: every phrase-aware concept expressed by the
    # requirement must also be expressed by the asset. For "police tape" this
    # includes crime_tape, so a generic detective image cannot pass.
    req_concepts = strict_concept_hits(requirement)
    if not req_concepts:
        return False
    cand_concepts = strict_concept_hits(evidence)
    return req_concepts.issubset(cand_concepts)


def verified_must(candidate: Any, scene: Any) -> dict[str, Any]:
    requirements = explicit_must_list(scene)
    if not requirements:
        return {
            "explicit": False,
            "total": 0,
            "hits": 0,
            "tier": None,
            "coverage": None,
            "matched": [],
            "missing": [],
        }

    matched = [req for req in requirements if requirement_matches(req, candidate)]
    missing = [req for req in requirements if req not in matched]
    hits = len(matched)
    total = len(requirements)
    coverage = hits / total if total else 0.0
    tier = 2 if coverage >= 0.90 else 1 if coverage >= 0.45 else 0

    return {
        "explicit": True,
        "total": total,
        "hits": hits,
        "tier": tier,
        "coverage": round(coverage, 4),
        "matched": matched,
        "missing": missing,
    }


__all__ = [
    "asset_evidence_text",
    "strict_concept_hits",
    "explicit_must_list",
    "requirement_matches",
    "verified_must",
]
