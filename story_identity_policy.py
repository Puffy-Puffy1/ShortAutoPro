"""Deterministic historical identity anchors for documentary scene acquisition.

Mission/person identity is checked against returned asset metadata, while
observable objects remain pixel-verified. Scene scope is intentionally local:
a later historical background section must not inherit the featured mission.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _items(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if str(item or "").strip()]
    return []


def _append(values: list[str], *items: str, limit: int = 6) -> list[str]:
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
    pixel_must: tuple[str, ...],
    metadata_anchors: tuple[str, ...] = (),
    alt_queries: tuple[str, ...] = (),
    avoid: tuple[str, ...] = (),
    preferred_visuals: tuple[str, ...] = (),
) -> None:
    """Replace stale visual anchors with the correct scene-specific contract."""
    scene["query"] = query
    scene["alt_queries"] = list(dict.fromkeys((query, *alt_queries)))[:3]
    scene["metadata_only_must"] = _append([], *metadata_anchors)
    scene["must_have"] = _append(
        [], *pixel_must, *metadata_anchors, limit=8
    )
    scene["avoid"] = _append(
        _items(scene.get("avoid")), *avoid, limit=12
    )
    scene["preferred_visuals"] = _append(
        _items(scene.get("preferred_visuals")), *preferred_visuals, limit=8
    )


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
        _set_scene(scene, **kwargs)
        changes.append({
            "scene": int(scene.get("scene", index + 1)),
            "rule": rule,
            "pixel_must": list(scene["must_have"]),
            "metadata_only_must": list(scene["metadata_only_must"]),
            "query": scene["query"],
        })

    apollo_indices = [
        i for i, segment in enumerate(segments)
        if "apollo 11" in segment
    ]
    apollo_start = apollo_indices[0] if apollo_indices else None
    sputnik_indices = [
        i for i, segment in enumerate(segments)
        if "sputnik 1" in segment
    ]
    sputnik_index = sputnik_indices[0] if sputnik_indices else None
    cold_war_indices = [
        i for i, segment in enumerate(segments) if "guerra fria" in segment
    ]
    mission_identity_tokens = (
        "apollo 11", "lua", "aterriss", "astronaut", "celebr",
        "condecor", "homenag", "modulo lunar", "capsula", "retorn",
        "oceano pacifico", "collins", "columbia", "orbita", "eagle",
        "armstrong", "aldrin", "pousaram", "espaconave", "amostra",
        "coletaram", "material", "quilogramas", "rochas", "corrida espacial",
    )

    def is_mission_related(scene_index: int) -> bool:
        segment = segments[scene_index]
        previous_mentions_armstrong = (
            scene_index > 0 and "armstrong" in segments[scene_index - 1]
        )
        return any(token in segment for token in mission_identity_tokens) or (
            "frase" in segment and previous_mentions_armstrong
        )

    for index, segment in enumerate(segments):
        # The opening hook is an intentional teaser for the Soviet Sputnik
        # launch explained later. Do not let the AI reinterpret it as Saturn V.
        if (
            "lancamento" in segment
            and "aterrorizou" in segment
            and "corrida espacial" in segment
        ):
            update(
                index,
                "sputnik_launch_hook",
                query="Sputnik 1 Soviet Union rocket launch 1957 historical archival photograph",
                pixel_must=("rocket",),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Soviet Sputnik 1 launch 4 October 1957 historical archive",
                    "Sputnik 1 rocket launch early space age period photograph",
                ),
                avoid=("Saturn V", "Apollo launch", "NASA Black Brant", "modern test rocket", "CGI rocket"),
                preferred_visuals=("1957 period photograph", "Soviet Union launch vehicle"),
            )

        # The Cold War context can be split across adjacent scene segments by
        # the semantic splitter. Keep the historical map and the geopolitical
        # globe linked without leaking Apollo 11 identity into either scene.
        adjacent_cold_war = any(
            abs(index - cold_index) <= 2 for cold_index in cold_war_indices
        )
        if "guerra fria" in segment:
            update(
                index,
                "cold_war_geopolitical_map",
                query="Cold War geopolitical world map United States Soviet Union 1960s historical atlas",
                pixel_must=("map",),
                metadata_anchors=("Cold War",),
                alt_queries=(
                    "1960s Cold War political world map United States USSR archive",
                    "historical Cold War geopolitical map NATO Warsaw Pact 1960s",
                ),
                avoid=("modern digital map", "fantasy map", "Apollo mission patch"),
                preferred_visuals=("period printed atlas", "mid twentieth century political map", "Soviet Union context"),
            )
        elif adjacent_cold_war and (
            "uniao sovietica" in segment or "disputa geopolitica" in segment
        ):
            update(
                index,
                "cold_war_geopolitical_rivalry",
                query="United States Soviet Union Cold War geopolitical globe historical photograph 1960s",
                pixel_must=("globe",),
                metadata_anchors=("Cold War",),
                alt_queries=(
                    "Cold War United States USSR geopolitical globe archive photograph",
                    "1960s political globe United States Soviet Union historical image",
                ),
                avoid=("modern digital globe", "fantasy map", "Apollo mission patch"),
                preferred_visuals=("mid twentieth century classroom globe", "Soviet Union context"),
            )

        if "decada de 1950" in segment or (
            "1950" in segment and "1960" in segment
        ):
            update(
                index,
                "late_1950s_early_1960s_period",
                query="late 1950s early 1960s newspaper headlines historical archive photograph",
                pixel_must=("newspaper",),
                metadata_anchors=(),
                alt_queries=(
                    "1950s newspaper archive front page Cold War headlines",
                    "early 1960s printed newspaper historical photograph",
                ),
                avoid=("modern newspaper layout", "smartphone", "digital tablet", "contemporary typography"),
                preferred_visuals=("late 1950s to early 1960s period", "printed paper archive"),
            )

        soviet_launch = (
            "soviet" in segment
            and any(token in segment for token in ("lancamento", "lancaram", "lancar", "foguete"))
        )
        if soviet_launch and (
            sputnik_index is not None and abs(sputnik_index - index) <= 4
        ):
            update(
                index,
                "soviet_sputnik_launch",
                query="Soviet Union Sputnik 1 launch 1957 historical archival photograph",
                pixel_must=("rocket",),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Sputnik 1 October 4 1957 Soviet launch historical photo",
                    "1957 Soviet artificial satellite launch archive photograph",
                ),
                avoid=("NASA Black Brant", "modern test rocket", "commercial launch", "Saturn V"),
                preferred_visuals=("1957 archival photograph", "Soviet Union launch vehicle"),
            )

        if "sputnik 1" in segment and any(
            token in segment for token in ("lancamento", "lancaram", "lancar", "foguete")
        ):
            update(
                index,
                "sputnik_1_launch_identity",
                query="Sputnik 1 Soviet Union launch vehicle rocket launch 1957 historical archival photograph",
                pixel_must=("rocket",),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Sputnik 1 October 4 1957 Soviet rocket launch historical photo",
                    "1957 Soviet artificial satellite launch vehicle archive photograph",
                ),
                avoid=("Saturn V", "Apollo launch", "NASA Black Brant", "modern test rocket", "CGI rocket"),
                preferred_visuals=("1957 period launch photograph", "Soviet Union launch vehicle"),
            )
        elif "sputnik 1" in segment:
            update(
                index,
                "sputnik_1_identity",
                query="Sputnik 1 first artificial satellite Soviet Union 1957 historical archival photograph",
                pixel_must=("satellite", "sphere"),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Sputnik 1 October 1957 Soviet satellite historic photograph",
                    "original Sputnik 1 first artificial satellite archive image",
                ),
                avoid=("solar panels", "modern communication satellite", "music box", "souvenir", "toy", "decorative replica"),
                preferred_visuals=("original 1957 satellite design", "metallic spherical satellite"),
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
                pixel_must=("satellite", "sphere"),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Sputnik 1 first satellite Earth orbit 1957 archive",
                    "historic Soviet Sputnik satellite in orbit around Earth",
                ),
                avoid=("Landsat", "Earth observation satellite poster", "modern mission poster", "solar panels"),
                preferred_visuals=("original Sputnik spherical body", "1957 period image"),
            )

        if (
            sputnik_index is not None
            and index > sputnik_index
            and "temores" in segment
        ):
            update(
                index,
                "sputnik_world_reaction",
                query="1957 Sputnik 1 world reaction newspaper headlines international archival photograph",
                pixel_must=("newspaper",),
                metadata_anchors=("Sputnik 1",),
                alt_queries=(
                    "Sputnik 1 launch 1957 newspaper front page world reaction",
                    "1957 international press coverage Sputnik Soviet satellite archive",
                ),
                avoid=("modern television", "social media", "digital screen", "contemporary newspaper"),
                preferred_visuals=("1957 period press coverage", "printed international newspaper"),
            )

        # Mission identity applies only to scenes that actually depict the
        # mission: landing, return, astronauts, celebrations, or honors.
        previous_mentions_armstrong = (
            index > 0 and "armstrong" in segments[index - 1]
        )
        mission_related = is_mission_related(index)
        nearby_landing_context = (
            apollo_start is not None
            and index < apollo_start
            and apollo_start - index <= 2
            and any(token in segment for token in (
                "lua", "astronaut", "pisaram", "alcancou"
            ))
        )
        if (
            apollo_start is not None
            and (index >= apollo_start or nearby_landing_context)
            and mission_related
            and "guerra fria" not in segment
            and "uniao sovietica" not in segment
            and "sputnik" not in segment
        ):
            metadata = ("Apollo 11",)
            if "corrida espacial" in segment:
                update(
                    index,
                    "apollo_11_space_race_context",
                    query="Apollo 11 mission control room July 1969 historical NASA photograph",
                    pixel_must=("control room",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 Mission Control Center July 1969 historic NASA archive",
                        "NASA flight controllers Apollo 11 lunar landing control room 1969 photograph",
                    ),
                    avoid=(
                        "Gemini", "Gemini-Titan", "training simulation",
                        "1965", "1964", "mock mission", "modern control room",
                    ),
                    preferred_visuals=("Apollo 11 Mission Control", "July 1969 NASA archive"),
                )
            elif "saturn v" in segment and any(token in segment for token in (
                "lancad", "lancamento", "foguete"
            )):
                update(
                    index,
                    "apollo_11_saturn_v_launch",
                    query="Apollo 11 Saturn V rocket launch Kennedy Space Center 16 July 1969 historical NASA photograph",
                    pixel_must=("rocket",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Saturn V Apollo 11 launch vehicle liftoff July 16 1969 NASA archive",
                        "Apollo 11 Saturn V rocket launch pad 39A historical photograph",
                    ),
                    avoid=(
                        "lunar module on the Moon", "museum spacesuit",
                        "rocket model", "modern rocket", "test rocket", "CGI rocket",
                    ),
                    preferred_visuals=("Saturn V launch vehicle", "Kennedy Space Center 1969"),
                )
            elif any(token in segment for token in (
                "coletaram", "amostra", "amostras", "quilogramas", "material", "rochas"
            )):
                update(
                    index,
                    "apollo_11_lunar_sample_collection",
                    query="Apollo 11 astronauts collecting lunar rock samples on the Moon 1969 historical NASA photograph",
                    pixel_must=("astronaut", "rock"),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 lunar surface sample collection astronaut 1969 NASA archive",
                        "Buzz Aldrin Neil Armstrong collecting Moon rocks Apollo 11 historical photograph",
                    ),
                    avoid=(
                        "Mars", "Mars rover", "Perseverance", "Martian sample tubes",
                        "modern planetary mission", "museum display",
                    ),
                    preferred_visuals=("Apollo 11 lunar sample collection", "1969 lunar surface photography"),
                )
            elif any(token in segment for token in (
                "atividade extraveicular", "fora da espac", "duas horas e quinze",
                "duas horas e meia fora", "2h15", "e v a",
            )):
                update(
                    index,
                    "apollo_11_extravehicular_activity",
                    query="Apollo 11 astronauts extravehicular activity moonwalk on lunar surface 1969 historical NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 EVA astronauts working on lunar surface 1969 NASA archive",
                        "Neil Armstrong Buzz Aldrin Apollo 11 moonwalk historical photograph",
                    ),
                    avoid=("museum display", "spacesuit mannequin", "modern reenactment", "CGI"),
                    preferred_visuals=("Apollo 11 EVA", "1969 lunar surface photography"),
                )
            elif any(token in segment for token in (
                "collins", "columbia", "orbita"
            )):
                update(
                    index,
                    "apollo_11_collins_lunar_orbit",
                    query="Apollo 11 Michael Collins Columbia command module lunar orbit historical NASA photograph",
                    pixel_must=("spacecraft",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Michael Collins Apollo 11 command module lunar orbit 1969 archive",
                        "Apollo 11 Columbia spacecraft orbiting the Moon historical image",
                    ),
                    avoid=("commercial airplane", "museum model", "modern spacecraft"),
                    preferred_visuals=("Apollo 11 Command Module Columbia", "1969 orbital mission photograph"),
                )
            elif "armstrong" in segment and any(token in segment for token in (
                "primeiro", "humano", "pisar", "passo"
            )):
                update(
                    index,
                    "apollo_11_armstrong_first_step",
                    query="Neil Armstrong first steps on the lunar surface Apollo 11 1969 historical NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Neil Armstrong Apollo 11 first man on the Moon 1969 NASA archive",
                        "Apollo 11 astronaut walking on lunar surface historic photograph",
                    ),
                    avoid=("museum display", "spacesuit mannequin", "spacesuit replica", "modern reenactment"),
                    preferred_visuals=("Neil Armstrong lunar surface", "Apollo 11 1969 archive"),
                )
            elif any(token in segment for token in (
                "neil armstrong", "buzz aldrin", "tripulacao", "formavam a tripulacao"
            )) and not any(token in segment for token in ("pousaram", "pousar", "eagle")):
                update(
                    index,
                    "apollo_11_crew_identity",
                    query="Apollo 11 crew portrait Neil Armstrong Buzz Aldrin Michael Collins 1969 historical NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 crew three astronauts Armstrong Aldrin Collins NASA archive",
                        "Neil Armstrong Buzz Aldrin Michael Collins Apollo 11 crew portrait",
                    ),
                    avoid=("museum wax figures", "spacesuit mannequins", "modern reenactment"),
                    preferred_visuals=("Apollo 11 three-person crew", "1969 NASA archive"),
                )
            elif "apollo 11" in segment and (
                "minutos finais" in segment
                or ("antes" in segment and "pousar" in segment and "lua" in segment)
            ):
                update(
                    index,
                    "apollo_11_final_approach_context",
                    query="Apollo 11 lunar landing mission astronauts 1969 historical NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 astronauts lunar landing historic mission NASA archive",
                        "Apollo 11 crew lunar surface 1969 period photograph",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 Apollo 11 mission archive", "lunar landing context"),
                )
            elif "apollo 11" in segment and (
                "corrida espacial" in segment or "encerrou" in segment
            ):
                update(
                    index,
                    "apollo_11_mission_summary",
                    query="Apollo 11 astronauts mission crew historical NASA photograph 1969",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 crew portrait historic NASA archival photo",
                        "Apollo 11 astronauts 1969 mission team historical photograph",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 period NASA archive", "Apollo 11 crew"),
                )
            elif "apollo 11" in segment:
                update(
                    index,
                    "apollo_11_lunar_module",
                    query="Apollo 11 lunar module Eagle spacecraft historical NASA photograph 1969",
                    pixel_must=("spacecraft",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 lunar module Eagle 1969 NASA archive",
                        "Apollo 11 Eagle spacecraft historic mission photograph",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 mission archive", "lunar module Eagle"),
                )
            elif any(token in segment for token in ("collins", "columbia", "orbita")):
                update(
                    index,
                    "apollo_11_collins_lunar_orbit",
                    query="Apollo 11 Michael Collins Columbia command module lunar orbit historical NASA photograph",
                    pixel_must=("spacecraft",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Michael Collins Apollo 11 command module lunar orbit 1969 archive",
                        "Apollo 11 Columbia spacecraft orbiting the Moon historical image",
                    ),
                    avoid=(),
                    preferred_visuals=("Apollo 11 Command Module Columbia", "1969 orbital mission photograph"),
                )
            elif any(token in segment for token in ("eagle", "pousaram", "pousar")):
                update(
                    index,
                    "apollo_11_eagle_landing",
                    query="Apollo 11 Eagle lunar module landing on Moon 1969 historical NASA photograph",
                    pixel_must=("spacecraft",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 lunar module Eagle lunar descent 1969 NASA archive",
                        "Eagle lunar module Apollo 11 on Moon historic photograph",
                    ),
                    avoid=(),
                    preferred_visuals=("Apollo 11 lunar module Eagle", "1969 lunar landing archive"),
                )
            elif any(token in segment for token in ("lua", "aterriss", "homem")):
                update(
                    index,
                    "apollo_11_lunar_surface",
                    query="Apollo 11 astronaut lunar surface moonwalk 1969 historical NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 astronauts lunar surface historic NASA photograph",
                        "Neil Armstrong Buzz Aldrin Apollo 11 Moon landing archive",
                    ),
                    avoid=(
                        "museum display", "spacesuit exhibition", "mannequin",
                        "spacesuit replica", "modern reenactment",
                    ),
                    preferred_visuals=("1969 Apollo 11 mission archive", "lunar surface photography"),
                )
            elif "frase" in segment and previous_mentions_armstrong:
                update(
                    index,
                    "apollo_11_armstrong_quote",
                    query="Apollo 11 Neil Armstrong lunar surface astronaut 1969 historic NASA photograph",
                    pixel_must=("astronaut",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Neil Armstrong Apollo 11 on Moon historic photograph",
                        "Apollo 11 first Moon landing Armstrong archival photo",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 mission archive", "Neil Armstrong on the Moon"),
                )
            elif any(token in segment for token in ("celebr", "recebidos com enormes")):
                update(
                    index,
                    "apollo_11_welcome_parade",
                    query="Apollo 11 astronauts welcome home ticker tape parade 1969 historical photograph",
                    pixel_must=("crowd",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 crew New York ticker tape parade 1969 archive",
                        "Apollo 11 astronauts welcome home celebration historical photo",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 period news photography", "Apollo 11 crew welcome ceremony"),
                )
            elif any(token in segment for token in ("condecor", "homenag", "medal")):
                update(
                    index,
                    "apollo_11_medals",
                    query="Apollo 11 astronauts medal honors ceremony 1969 historical archival photograph",
                    pixel_must=("medal",),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 crew medal awards 1969 historical photograph",
                        "Apollo 11 astronauts receiving honors period archive",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 ceremony photograph", "period military or civilian medal"),
                )
            elif any(token in segment for token in ("astronaut", "retorn", "oceano pacifico", "terra")):
                update(
                    index,
                    "apollo_11_splashdown_recovery",
                    query="Apollo 11 command module Pacific Ocean splashdown recovery 1969 historical NASA photograph",
                    pixel_must=("capsule", "ocean"),
                    metadata_anchors=metadata,
                    alt_queries=(
                        "Apollo 11 command module Columbia splashdown Pacific Ocean recovery",
                        "Apollo 11 astronauts ocean recovery swimmers 1969 archive",
                    ),
                    avoid=(),
                    preferred_visuals=("1969 recovery archive", "Columbia command module"),
                )

        if "john f kennedy" in segment or "presidente john kennedy" in segment:
            update(
                index,
                "john_f_kennedy_identity",
                query="John F Kennedy 1961 space program address speaking at podium archival photograph",
                pixel_must=("person",),
                metadata_anchors=("John F. Kennedy",),
                alt_queries=(
                    "President John F Kennedy May 1961 space speech historical photo",
                    "John F Kennedy address on the space program 1961 archive",
                ),
                avoid=("studio microphone", "condenser microphone", "pop shield", "recording studio", "wrong president"),
                preferred_visuals=("1961 period photograph", "American presidential address"),
            )

    # Remove inherited Apollo 11 tags from unrelated background scenes. This
    # protects against stale maps being reprocessed by the visual director.
    for index, segment in enumerate(segments):
        mission_related = is_mission_related(index)
        if mission_related or "sputnik" in segment:
            continue
        scene = output[index]
        scene["metadata_only_must"] = [
            value for value in _items(scene.get("metadata_only_must"))
            if _norm(value) != "apollo 11"
        ]
        scene["must_have"] = [
            value for value in _items(scene.get("must_have"))
            if _norm(value) != "apollo 11"
        ]

    return output, changes


__all__ = ["apply_story_identity_policy"]
