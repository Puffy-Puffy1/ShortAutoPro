"""Deterministic historical identity anchors for documentary scene acquisition.

Identity requirements are checked against the returned asset's own descriptive
metadata. Physical objects remain pixel-verified by the media visual verifier.
This policy is deliberately narrow and activates only for an Apollo 11 story.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _append(values: list[str], *items: str, limit: int = 4) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for value in [*values, *items]:
        item = " ".join(str(value or "").split())
        key = _norm(item)
        if item and key and key not in seen and len(output) < limit:
            output.append(item)
            seen.add(key)
    return output


def _set_scene(
    scene: dict[str, Any],
    *,
    query: str,
    metadata_anchors: tuple[str, ...],
    alt_queries: tuple[str, ...] = (),
    avoid: tuple[str, ...] = (),
) -> None:
    scene["query"] = query
    scene["alt_queries"] = list(dict.fromkeys((query, *alt_queries)))[:3]

    must = scene.get("must_have")
    if isinstance(must, str):
        must = [must]
    if not isinstance(must, list):
        must = []
    # Physical anchors stay subject to pixel-level verification. Identity and
    # period anchors are additionally stored as metadata-only requirements.
    scene["must_have"] = _append(must, *metadata_anchors)
    metadata_only = scene.get("metadata_only_must")
    if isinstance(metadata_only, str):
        metadata_only = [metadata_only]
    if not isinstance(metadata_only, list):
        metadata_only = []
    scene["metadata_only_must"] = _append(metadata_only, *metadata_anchors)
    old_avoid = scene.get("avoid")
    if isinstance(old_avoid, str):
        old_avoid = [old_avoid]
    if not isinstance(old_avoid, list):
        old_avoid = []
    scene["avoid"] = _append(old_avoid, *avoid, limit=10)


def apply_story_identity_policy(
    scenes: list[dict[str, Any]], topic: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Add source-verifiable identity anchors without changing narration."""
    output = [dict(scene) for scene in scenes]
    if "apollo 11" not in _norm(topic):
        return output, []

    segments = [_norm(scene.get("segment")) for scene in output]
    changes: list[dict[str, Any]] = []

    def update(index: int, rule: str, **kwargs: Any) -> None:
        scene = output[index]
        before = {
            "query": scene.get("query"),
            "must_have": list(scene.get("must_have") or []),
            "metadata_only_must": list(scene.get("metadata_only_must") or []),
        }
        _set_scene(scene, **kwargs)
        if before != {
            "query": scene.get("query"),
            "must_have": list(scene.get("must_have") or []),
            "metadata_only_must": list(scene.get("metadata_only_must") or []),
        }:
            changes.append({
                "scene": int(scene.get("scene", index + 1)),
                "rule": rule,
                "metadata_only_must": list(scene["metadata_only_must"]),
            })

    sputnik_indices = [i for i, segment in enumerate(segments) if "sputnik 1" in segment]
    sputnik_index = sputnik_indices[0] if sputnik_indices else None
    apollo_indices = [i for i, segment in enumerate(segments) if "apollo 11" in segment]
    apollo_start = apollo_indices[0] if apollo_indices else None

    for index, segment in enumerate(segments):
        number = index + 1
        scene = output[index]

        if "guerra fria" in segment and ("plena" in segment or number == 1):
            update(
                index,
                "cold_war_period_map",
                query="Cold War political world map circa 1960 historical archival image",
                metadata_anchors=("Cold War", "1960"),
                alt_queries=(
                    "1960 Cold War geopolitical map NATO Warsaw Pact archive",
                    "Cold War world political map early 1960s historical atlas",
                ),
                avoid=("1980 Cold War map", "late Cold War map"),
            )

        if (
            "estados unidos" in segment
            and ("disputa geopolitica" in segment or "no meio dessa disputa" in segment)
        ):
            update(
                index,
                "united_states_cold_war_context",
                query="United States Cold War early 1960s government archival photograph",
                metadata_anchors=("United States", "Cold War"),
                alt_queries=(
                    "United States Cold War 1961 historical government archive",
                    "American Cold War political history early 1960s photograph",
                ),
            )

        if "decada de 1950" in segment or "1950 e inicio da de 1960" in segment:
            update(
                index,
                "1950s_period_context",
                query="1950s early 1960s vintage city street historical archival photograph",
                metadata_anchors=("1950s",),
                alt_queries=(
                    "1950s city street period photograph vintage automobiles",
                    "early 1960s urban street historical photo archive",
                ),
                avoid=("modern city street", "contemporary traffic"),
            )

        soviet_launch = (
            "soviet" in segment
            and any(token in segment for token in ("lancamento", "lancaram", "lancar", "foguete"))
        )
        if soviet_launch and sputnik_index is not None and sputnik_index - index <= 4:
            update(
                index,
                "soviet_sputnik_launch",
                query="Soviet Union Sputnik 1 launch 1957 historical archival photograph",
                metadata_anchors=("Sputnik 1", "Soviet Union"),
                alt_queries=(
                    "Sputnik 1 October 4 1957 Soviet launch historical photo",
                    "1957 Soviet artificial satellite launch archive photograph",
                ),
                avoid=("NASA Black Brant", "modern test rocket", "commercial launch"),
            )

        if "sputnik 1" in segment:
            update(
                index,
                "sputnik_1_identity",
                query="Sputnik 1 first artificial satellite 1957 launch historical archival photograph",
                metadata_anchors=("Sputnik 1", "Soviet Union"),
                alt_queries=(
                    "Sputnik 1 October 1957 Soviet satellite historic photograph",
                    "original Sputnik 1 satellite launch archival image",
                ),
                avoid=("music box", "souvenir", "toy", "decorative replica"),
            )
        elif (
            sputnik_index is not None
            and index > sputnik_index
            and ("primeiro satelite artificial" in segment or "satellite artificial" in segment)
        ):
            update(
                index,
                "sputnik_first_satellite_continuity",
                query="Sputnik 1 first artificial satellite orbiting Earth historical archival photograph",
                metadata_anchors=("Sputnik 1", "Soviet Union"),
                alt_queries=(
                    "Sputnik 1 first satellite Earth orbit 1957 archive",
                    "historic Soviet Sputnik satellite in orbit around Earth",
                ),
                avoid=("Landsat", "Earth observation satellite poster", "modern mission poster"),
            )

        if apollo_start is not None and index >= apollo_start:
            # Keep the specific mission attached to the remainder of the story.
            existing = scene.get("metadata_only_must")
            if isinstance(existing, str):
                existing = [existing]
            if not isinstance(existing, list):
                existing = []
            scene["metadata_only_must"] = _append(existing, "Apollo 11")
            existing_must = scene.get("must_have")
            if isinstance(existing_must, str):
                existing_must = [existing_must]
            if not isinstance(existing_must, list):
                existing_must = []
            scene["must_have"] = _append(existing_must, "Apollo 11")
            changes.append({
                "scene": int(scene.get("scene", number)),
                "rule": "apollo_11_story_continuity",
                "metadata_only_must": list(scene["metadata_only_must"]),
            })

        if "apollo 11" in segment and "corrida espacial" in segment:
            update(
                index,
                "apollo_11_saturn_v",
                query="Apollo 11 Saturn V rocket mission 1969 historical archival photograph",
                metadata_anchors=("Saturn V",),
                alt_queries=(
                    "Apollo 11 Saturn V launch historical NASA archive",
                    "Apollo 11 mission Saturn V rocket period photograph",
                ),
                avoid=("Ares I-X", "modern test rocket", "Artemis", "Space Launch System"),
            )

        if "john f kennedy" in segment or "presidente john kennedy" in segment:
            update(
                index,
                "john_f_kennedy_identity",
                query="John F Kennedy 1961 space program address speaking at podium archival photograph",
                metadata_anchors=("John F. Kennedy", "1961"),
                alt_queries=(
                    "President John F Kennedy May 1961 space speech historical photo",
                    "John F Kennedy address on the space program 1961 archive",
                ),
                avoid=("studio microphone", "condenser microphone", "pop shield", "recording studio"),
            )

        if any(token in segment for token in ("lua", "aterrissar", "aterrissaram", "homem")) and apollo_start is not None and index > apollo_start:
            update(
                index,
                "apollo_11_lunar_surface",
                query="Apollo 11 lunar landing astronaut moonwalk 1969 historical archival photograph",
                metadata_anchors=("1969",),
                alt_queries=(
                    "Apollo 11 astronauts lunar surface historic NASA photograph 1969",
                    "Neil Armstrong Buzz Aldrin Apollo 11 Moon landing archive",
                ),
                avoid=("Apollo 16", "Apollo 17", "Lunar Rover panorama Apollo 16"),
            )

        if "celebracoes" in segment or "celebracao" in segment or "recebidos com enormes" in segment:
            update(
                index,
                "apollo_11_welcome_parade",
                query="Apollo 11 astronauts welcome home ticker tape parade 1969 historical photograph",
                metadata_anchors=("1969",),
                alt_queries=(
                    "Apollo 11 crew New York ticker tape parade 1969 archive",
                    "Apollo 11 astronauts welcome home celebration historical photo",
                ),
                avoid=("Desert Storm", "Gulf War", "military service parade"),
            )

        if "condecoracoes" in segment or "homenagens" in segment or "medal" in segment:
            update(
                index,
                "apollo_11_medals",
                query="Apollo 11 astronauts 1969 medal honors ceremony historical archival photograph",
                metadata_anchors=("1969",),
                alt_queries=(
                    "Apollo 11 crew medal awards 1969 historical photograph",
                    "Apollo 11 astronauts receiving honors period archive",
                ),
                avoid=("2022", "Astronaut Hall of Fame", "Sandra Magnus", "modern induction ceremony"),
            )

    return output, changes


__all__ = ["apply_story_identity_policy"]
