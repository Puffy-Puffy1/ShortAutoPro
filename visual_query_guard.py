#!/usr/bin/env python3
"""Fail-closed guard against generic/repeated visual search queries.

The guard never rewrites narration. It only repairs visual search metadata when
upstream AI falls back to generic stock prompts or repeats the same query across
many scenes. This keeps Stage 6 scene-specific even during API degradation.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from runtime_config import env_short_id

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", os.path.expanduser("~/ShortAutoPro"))).resolve()
SID = env_short_id()
R = BASE / "roteiros"
MAP = R / f"scene_map_{SID}.json"
REPORT = R / f"visual_query_guard_{SID}.json"

GENERIC_MARKERS = {
    "documentary visual context scene",
    "documentary context archival visual",
    "documentary scene",
    "documentary detail scene",
    "documentary context",
    "archival documentary context",
}

STOP = {
    "a","ao","aos","aquela","aquele","aqueles","as","ate","com","como","da","das","de","dela","dele",
    "deles","do","dos","e","ela","ele","eles","em","entre","era","essa","esse","esta","este","foi","foram",
    "ha","isso","ja","mais","mas","na","nas","no","nos","o","os","ou","para","pela","pelas","pelo","pelos",
    "por","porque","que","se","sem","ser","seu","sua","suas","tambem","tem","teve","um","uma","umas","uns",
    "the","and","with","from","that","this","was","were","into","over","under","about","after","before",
}

TRANSLATE = {
    "igreja":"church","capela":"chapel","casa":"house","rua":"street","estrada":"road","cidade":"city",
    "escola":"school","hospital":"hospital","floresta":"forest","mata":"forest","rio":"river","ponte":"bridge",
    "policia":"police","policial":"police","crime":"crime","assassinato":"murder","morte":"death",
    "desaparecimento":"disappearance","desapareceu":"missing","desaparecida":"missing","desaparecido":"missing",
    "mulher":"woman","homem":"man","crianca":"child","familia":"family","noite":"night","documento":"document",
    "documentos":"documents","carta":"letter","foto":"photograph","fotografia":"photograph","arquivo":"archive",
    "misterio":"mystery","misterioso":"mysterious","testemunha":"witness","testemunhas":"witnesses",
    "investigacao":"investigation","caso":"case","hotel":"hotel","quarto":"room","carro":"car","veiculo":"vehicle",
    "cemiterio":"cemetery","fazenda":"farm","praia":"beach","mar":"sea","montanha":"mountain","caverna":"cave",
    "lua":"moon","espaco":"space","espacial":"space","voo":"flight","missao":"mission","missoes":"missions",
    "astronauta":"astronaut","astronautas":"astronauts","modulo":"module","modulos":"modules",
    "lunar":"lunar","foguete":"rocket","foguetes":"rockets","orbita":"orbit","orbital":"orbital",
    "comando":"command","servico":"service","tripulado":"crewed","tripulada":"crewed",
    "superficie":"surface","espaconave":"spacecraft","nave":"spacecraft","pouso":"landing",
    "alunissagem":"moon landing","terra":"Earth","terrestre":"Earth","lancamento":"launch",
    "satelite":"satellite","amostras":"samples","transmitida":"broadcast","televisao":"television",
    "usaram":"used","usou":"used","estagio":"stage","subida":"ascent","sairem":"exit",
    "sair":"exit","acoplarem":"dock","acoplar":"dock","abandonado":"discarded",
    "manobras":"maneuvers","colocaram":"placed","trajetoria":"trajectory","volta":"return",
    "retornaram":"returned","retornou":"returned","seguranca":"safely","amerissaram":"splashed",
    "oceano":"ocean","pacifico":"Pacific","julho":"July","dias":"days","transmitida":"broadcast",
    "mundialmente":"worldwide","pisou":"stepped","falou":"said","palavras":"words",
    "ficaram":"became","famosas":"famous","homem":"man","humanidade":"humanity",
    "corrida":"race","encerrou":"ended","realizou":"achieved","objetivo":"goal",
    "nacional":"national","estabelecido":"established","presidente":"president",
    "primeiro":"first","primeira":"first","humano":"human","superficie":"surface","rochas":"rocks",
    "coletaram":"collected","instrumentos":"instruments","cientificos":"scientific",
    "imagens":"images","lancada":"launched","foguete":"rocket","florida":"Florida",
    "orbita":"orbit","alunissaram":"landed","alunissagem":"moon landing",
    "levou":"carried","voo":"flight","piloto":"pilot","pilotar":"pilot",
    "voaram":"flew","aterrissaram":"landed","pousaram":"landed","pisar":"step",
    "pisou":"stepped","armstrong":"Armstrong","responsavel":"responsible",
    "norte-americano":"American","tornou-se":"became","fora":"outside",
    "espaçonave":"spacecraft","espaconave":"spacecraft","coletaram":"collected",
    "material":"material","terra":"Earth","collins":"Collins","comando":"command",
    "servico":"service","serviço":"service","columbia":"Columbia","amostras":"samples",
    "quilogramas":"kilograms","rochas":"rocks","externa":"extravehicular",
}

def clean(v: Any) -> str:
    return " ".join(str(v or "").replace("\n", " ").split())

def norm(v: Any) -> str:
    s = unicodedata.normalize("NFKD", clean(v))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())

def words(v: Any) -> list[str]:
    return re.findall(r"[A-Za-zÀ-ÿ0-9'-]+", clean(v))

def atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

def load() -> dict[str, Any]:
    data = json.loads(MAP.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise ValueError("scene_map invalido")
    return data

def topic_text() -> str:
    for path in (R / f"used_topic_{SID}.txt", R / f"topic_{SID}.txt"):
        try:
            value = clean(path.read_text(encoding="utf-8"))
            if value:
                return value
        except OSError:
            pass
    return ""

def named_phrases(value: Any) -> list[str]:
    """Keep multi-word proper names intact in local fallback search queries."""
    pattern = re.compile(
        r"\b[A-ZÀ-ÖØ-Þ][a-zà-ÿ'-]+(?:\s+(?:[A-ZÀ-ÖØ-Þ][a-zà-ÿ'-]+|\d{1,3})){1,2}\b"
    )
    phrases: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(clean(value)):
        parts = [
            part for part in words(match.group(0))
            if norm(part) not in STOP
        ]
        if len(parts) < 2:
            continue
        phrase = " ".join(parts)
        key = norm(phrase)
        if key and key not in seen:
            seen.add(key)
            phrases.append(phrase)
    return phrases


def salient(scene: dict[str, Any], topic: str) -> list[str]:
    segment = clean(scene.get("segment"))
    context = clean(scene.get("visual_context"))
    main_subject = clean(scene.get("main_subject"))
    location = clean(scene.get("location"))
    environment = clean(scene.get("environment"))
    # Topic identity and the exact narrated segment must outrank incidental
    # names that occur later in the full source sentence.
    phrase_sources = [topic, segment, main_subject, context, location, environment]
    sources = [segment, context, main_subject, location, environment, topic]
    placeholders = {
        "video scene context", "scene context", "documentary subject",
        "documentary context", "historical scene",
    }
    sources = [value for value in sources if norm(value) not in placeholders]
    proper_phrases: list[str] = []
    seen_phrases: set[str] = set()
    for source in phrase_sources:
        for phrase in named_phrases(source):
            key = norm(phrase)
            if key and key not in seen_phrases:
                seen_phrases.add(key)
                proper_phrases.append(phrase)

    phrase_components = {
        norm(part)
        for phrase in proper_phrases
        for part in words(phrase)
    }
    proper: list[str] = []
    normal: list[str] = []
    seen: set[str] = set()
    for source in sources:
        for raw in words(source):
            n = norm(raw)
            if (
                len(n) < 4
                or n in STOP
                or n.isdigit()
                or n in seen
                or n in phrase_components
            ):
                continue
            seen.add(n)
            out = TRANSLATE.get(n, raw)
            if raw[:1].isupper() and raw.lower() != raw:
                proper.append(out)
            else:
                normal.append(out)
    merged = proper_phrases + normal + proper
    return merged[:8]

def normalize_apollo_opening_scene(scene: dict[str, Any], topic: str) -> bool:
    """Replace generic first-minute searches with distinct NASA Apollo 11 sources."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))

    if re.search(r"\barmstrong\s+tornou-se\s+o\s+primeiro\s+humano\b", segment):
        primary = (
            "File:AS11-37-5528 - Apollo 11 - Apollo 11 Mission image - "
            "Neil A. Armstrong inside the Lunar Module after EVA - "
            "NARA - 16683662.jpg"
        )
        alternatives = [
            "File:Apollo AS11-37-5528.jpg",
            "File:Neil Armstrong.jpg",
            "File:AS11-37-5529 - Apollo 11 - Apollo 11 Mission image - Neil A. Armstrong inside the Lunar Module after EVA - NARA - 16683665.jpg",
        ]
        main_subject = "Neil Armstrong inside the Apollo 11 Lunar Module after completing the first lunar EVA"
        environment = "inside the Eagle Lunar Module on the Moon after the Apollo 11 surface excursion"
        era = "20 July 1969"
        note = (
            "NARA image AS11-37-5528 shows Apollo 11 commander Neil Armstrong inside "
            "the Lunar Module after completion of the EVA, photographed by Buzz Aldrin. "
            "It is a post-EVA contextual portrait, not a photograph of the exact first step."
        )
        shot_type = "medium"
        location = "inside Lunar Module Eagle on the Moon"
    elif re.search(r"\b(?:astronautas?\s+neil\s+armstrong\s+e\s+buzz|neil\s+armstrong\s+and\s+buzz\s+aldrin)\b", segment):
        primary = "File:A Man on the Moon, AS11-40-5903.png"
        alternatives = [
            "File:A Man on the Moon, AS11-40-5903 (21039130393).jpg",
            "File:AS11-40-5903 - Buzz Aldrin by Neil Armstrong (full frame).jpg",
            "File:Aldrin Apollo 11 original.jpg",
        ]
        main_subject = "Buzz Aldrin on the lunar surface with Neil Armstrong reflected in his helmet visor"
        environment = "Apollo 11 extravehicular activity on the lunar surface, July 1969"
        era = "20 July 1969"
        note = (
            "NASA Hasselblad image AS11-40-5903 shows Buzz Aldrin on the lunar "
            "surface. Neil Armstrong, who took the photograph, is visible in "
            "reflection on Aldrin's helmet visor. This is an accurate visual of "
            "both astronauts in the scene, with Armstrong represented by reflection."
        )
        shot_type = "medium"
        location = "Moon; Apollo 11 landing site"
    elif re.search(r"\b(?:apollo\s+11\s+foi\s+um\s+voo|apollo\s+11\s+was\s+a\s+flight)\b", segment):
        primary = (
            "File:AS11-36-5375 - Apollo 11 - Apollo 11 Mission image - "
            "Earth view - NARA - 16683193.jpg"
        )
        alternatives = [
            "File:Apollo11-13.png",
            "File:Apollo11-moon-mission.png",
            "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg",
        ]
        main_subject = "Earth viewed from Apollo 11 during the translunar flight phase"
        environment = "space between Earth and the Moon during the Apollo 11 mission"
        era = "July 1969"
        note = (
            "NARA image AS11-36-5375 documents an Earth view photographed during "
            "the translunar phase of Apollo 11. It is an in-flight mission photograph, "
            "not a launch or lunar-surface image."
        )
        shot_type = "wide"
        location = "translunar space between Earth and the Moon"
    elif re.search(r"\b(?:espacial tripulado|crewed spaceflight|crew assignment)\b", segment):
        primary = "File:Apollo 11 Crew (black and white).jpg"
        alternatives = [
            "File:Apollo XI - Prime Crew Portrait (S69-31740).jpg",
            "File:Saturn Apollo Program (8903695).jpg",
            "File:Apollo11 Aldrin Armstrong Collins 24mai1969.jpg",
        ]
        main_subject = "the three Apollo 11 prime crew astronauts in their official 1969 portrait"
        environment = "NASA crew portrait at Johnson Space Center in January 1969"
        era = "10 January 1969"
        note = (
            "NASA file S69-16681 depicts Edwin Aldrin, Neil Armstrong and Michael "
            "Collins during the Apollo 11 crew introduction. This is a pre-mission "
            "crew portrait, not an in-flight or lunar-surface photograph."
        )
        shot_type = "medium"
        location = "Johnson Space Center, Houston, Texas"
    elif re.search(r"\b(?:primeiro pouso na lua|first lunar landing|first landing on the moon)\b", segment):
        primary = "File:Apollo 11 Launch - GPN-2000-000629.jpg"
        alternatives = [
            "File:Apollo 11 Launched Via Saturn V Rocket.jpg",
            "File:Apollo 11 liftoff.jpg",
            "File:Apollo 11 launch.jpg",
        ]
        main_subject = "Apollo 11 Saturn V launch vehicle lifting off from Kennedy Space Center"
        environment = "Launch Complex 39A, Kennedy Space Center, Florida"
        era = "16 July 1969"
        note = (
            "NASA image GPN-2000-000629 documents the Saturn V liftoff that began "
            "Apollo 11. It provides launch context for the first lunar landing mission; "
            "it is not presented as an image of the landing itself."
        )
        shot_type = "wide"
        location = "Kennedy Space Center, Florida"
    else:
        return False

    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = location
    scene["era"] = era
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "human_context" if shot_type == "medium" else "environment"
    scene["shot_type"] = shot_type
    scene["visual_evidence_note"] = note
    scene["apollo_opening_visual_normalized"] = True
    return changed


def normalize_cta_closing_visual(scene: dict[str, Any], topic: str) -> bool:
    """Replace spoken call-to-action words with a topic-grounded closing shot."""
    segment = norm(clean(scene.get("segment")))
    query = norm(clean(scene.get("query")))
    cta_patterns = (
        r"\bcomente\b",
        r"\bcomentar\b",
        r"\bdeixe\s+(?:seu|sua)\s+comentario\b",
        r"\bqual\s+detalhe\b.*\bcomente\b",
        r"\bo\s+que\s+achou\b",
        r"\bwhat\s+do\s+you\s+think\b",
        r"\blet\s+us\s+know\b",
        r"\bcomment\s+below\b",
        r"\bsubscribe\b",
        r"\binscreva(?:-se)?\b",
    )
    if not any(re.search(pattern, segment) for pattern in cta_patterns):
        # Some scene maps keep the entire call-to-action only in the old query.
        if not any(re.search(pattern, query) for pattern in cta_patterns):
            return False

    topic_phrases = named_phrases(topic)
    anchor = topic_phrases[0] if topic_phrases else clean(topic)
    if not anchor:
        return False

    topic_norm = norm(anchor)
    if "apollo 11" in topic_norm:
        primary = "File:Apollo 11 lunar surface panoramic views (S69-44465).jpg"
        alternatives = [
            "File:Apollo 11 lunar surface panoramic views (S69-44464).jpg",
            "File:Apollo 11 lunar surface panoramic views (S69-44463).jpg",
            "File:Apollo 11 Mission image - Lunar surface and horizon (as11-40-5881).jpg",
        ]
        main_subject = "wide lunar-surface panorama photographed from Apollo 11 Lunar Module Eagle"
        environment = "Sea of Tranquility near the Apollo 11 Eagle landing site"
        location = "Sea of Tranquility, Moon"
        era = "20 July 1969"
    else:
        primary = f"{anchor} historical closing photograph"
        alternatives = [
            f"{anchor} archival photograph",
            f"{anchor} historic documentary image",
        ]
        main_subject = f"historical photograph representing {anchor}"
        environment = f"archival historical context for {anchor}"
        location = str(scene.get("location") or "").strip()
        era = str(scene.get("era") or "").strip()

    changed = (
        norm(clean(scene.get("query"))) != norm(primary)
        or norm(clean(scene.get("main_subject"))) != norm(main_subject)
    )
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = location
    scene["era"] = era
    scene["visual_context"] = primary
    scene["visual_mode"] = "environment"
    scene["shot_type"] = "wide"
    scene["narrative_role"] = "closing_visual"
    scene["visual_evidence_note"] = (
        "NASA Apollo 11 panoramic view of the lunar surface photographed from "
        "the Lunar Module while it rested on the Moon. This is a mission-context "
        "panorama, not a social-media icon, logo, thumbs-up symbol, or a new factual claim."
    )
    scene["cta_visual_normalized"] = True
    return changed


def normalize_apollo_surface_step_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use documented Apollo EVA boot/footprint imagery for the surface-step cue."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    is_first_surface_step = (
        bool(re.search(r"\b(?:armstrong|first human|primeiro humano)\b", combined))
        and bool(re.search(r"\b(?:a pisar|pisar na superficie|stepped onto the surface|first step)\b", segment))
        and bool(re.search(r"\b(?:lunar|lua|moon|superficie|surface)\b", combined))
        and not bool(re.search(r"\b(?:seis horas|six hours)\b", segment))
    )
    if not is_first_surface_step:
        return False

    primary = (
        "File:Close-up view of astronauts foot and footprint in lunar soil "
        "(as11-40-5880).jpg"
    )
    alternatives = [
        "File:Apollo 11 bootprint - GPN-2001-000014.jpg",
        "File:AS11-40-5877 - Apollo 11 - Apollo 11 Mission image - Astronaut bootprint on the lunar surface - NARA - 16685058.jpg",
        "File:AS11-40-5878 - Apollo 11 - Apollo 11 Mission image - Astronaut bootprint on the lunar surface - NARA - 16685061.jpg",
    ]
    main_subject = "Apollo 11 astronaut boot and footprint pressed into the lunar soil"
    environment = "close-up of the lunar surface during Apollo 11 extravehicular activity"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Moon; Apollo 11 landing site"
    scene["era"] = "20 July 1969"
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "object"
    scene["shot_type"] = "closeup"
    scene["visual_evidence_note"] = (
        "NASA Apollo 11 image AS11-40-5880 documents an astronaut's boot and "
        "footprint in lunar soil during the surface EVA. Use this as representative "
        "evidence of the first lunar walk; it does not identify the boot as "
        "Armstrong's or show the exact first step."
    )
    scene["apollo_surface_step_visual_normalized"] = True
    return changed


def normalize_apollo_first_step_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use a specific lunar-module ladder/EVA view for the first-step time cue."""
    topic_value = norm(topic)
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    is_apollo = "apollo 11" in topic_value
    is_first_step_context = (
        bool(re.search(r"\b(?:armstrong|first human|primeiro humano)\b", combined))
        and bool(re.search(r"\b(?:surface|superficie|lunar|lua|moon|pisar|stepped|step)\b", combined))
    )
    is_six_hour_segment = bool(re.search(r"\b(?:seis horas|six hours)\b", segment))
    if not (is_apollo and is_first_step_context and is_six_hour_segment):
        return False

    primary = "Apollo 11 lunar module ladder descent"
    alternatives = [
        "Apollo 11 Eagle lunar module ladder",
        "Apollo 11 EVA lunar surface 1969",
        "Apollo 11 astronaut lunar surface Hasselblad",
    ]
    main_subject = "lunar module ladder used by an astronaut descending to the Moon"
    environment = "Apollo 11 lunar surface EVA in July 1969"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Moon"
    scene["era"] = "July 1969"
    scene["visual_context"] = primary
    scene["visual_mode"] = "environment"
    scene["shot_type"] = "wide"
    scene["visual_evidence_note"] = (
        "Use a documented Apollo 11 lunar-module ladder/EVA view to illustrate "
        "the transition to the first surface walk; do not claim the still is "
        "a frame of Armstrong's exact first step."
    )
    scene["apollo_eva_visual_normalized"] = True
    return changed


def normalize_apollo_sample_mass_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use the returned lunar sample container for the narration's mass statistic."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    if not re.search(r"\b21\s*,?\s*5\s*(?:quilogramas|kg|kilograms)\b", segment):
        return False
    if not re.search(
        r"\b(?:material|lunar sample|amostras|sample return|lunar rocks)\b",
        " ".join((segment, context)),
    ):
        return False

    primary = (
        "File:First Apollo 11 Sample Return Containers - Unloading - Lunar Receiving Lab "
        "(LRL) - MSC (S69-40110).jpg"
    )
    alternatives = [
        "File:Apollo 11 Moon rocks 1.jpg",
        "File:Second (2nd) Apollo XI Sample Return Container - Vacuum Laboratory - MSC (S69-45507).jpg",
        "File:LUNAR SAMPLES - APOLLO 11 (S69-40749).jpg",
    ]
    main_subject = "Apollo 11 lunar sample return container holding material collected on the Moon"
    environment = "Lunar Receiving Laboratory, Manned Spacecraft Center, July 1969"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Lunar Receiving Laboratory, Houston, Texas"
    scene["era"] = "25 July 1969"
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "object"
    scene["shot_type"] = "medium"
    scene["visual_evidence_note"] = (
        "NASA/MSC image S69-40110 documents the first Apollo 11 sample-return "
        "container after arrival at the Lunar Receiving Laboratory. It represents "
        "the returned lunar material; the 21.5 kg quantity is a separate mission "
        "statistic and is not visually measured by this photograph."
    )
    scene["apollo_sample_mass_visual_normalized"] = True
    return changed


def normalize_apollo_sample_return_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use exact NASA/Commons Apollo 11 sample-collection photographs."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    has_sample_collection = bool(re.search(
        r"\b(?:coletaram|collected|lunar rock samples|moon rocks|amostras lunares)\b",
        combined,
    ))
    is_return_transition = bool(re.search(
        r"\b(?:volta a terra|return to earth|bring back to earth|trazer de volta)\b",
        segment,
    ))
    if not (has_sample_collection and is_return_transition):
        return False

    primary = "File:AS11-40-5964 (21037459754).jpg"
    alternatives = [
        "File:AS11-40-5963 (21634064266).jpg",
        "File:LUNAR SAMPLES - APOLLO 11 (S69-40749).jpg",
        "File:Apollo 11 Moon rocks 1.jpg",
    ]
    main_subject = "Apollo 11 astronaut Aldrin collecting a lunar drive-tube core sample on the Moon"
    environment = "Apollo 11 extravehicular activity on the lunar surface, July 1969"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Moon; Apollo 11 landing site"
    scene["era"] = "July 1969"
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "medium"
    scene["visual_evidence_note"] = (
        "NASA Apollo 11 Hasselblad image AS11-40-5964 documents Aldrin collecting "
        "lunar drive-tube sample 10005 during EVA. Alternative archival files show "
        "the core-sampling activity or Apollo 11 lunar material in the receiving "
        "laboratory. Do not claim these stills show the exact 21.5 kg total or the "
        "later transport sequence."
    )
    scene["apollo_sample_return_visual_normalized"] = True
    return changed

def normalize_apollo_collins_orbit_scene(scene: dict[str, Any], topic: str) -> bool:
    """Assign distinct, documented Apollo orbital views to each Collins beat."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    mentions_collins = bool(re.search(r"\b(?:michael collins|collins)\b", combined))
    mentions_columbia = bool(re.search(r"\bcolumbia\b", combined))
    mentions_command_module = bool(re.search(
        r"\b(?:modulo de comando|command module|command and service module|csm)\b",
        combined,
    ))
    mentions_lunar_orbit = bool(re.search(
        r"\b(?:orbita da lua|lunar orbit|orbiting the moon|lunar orbit)\b",
        combined,
    ))
    if not (mentions_collins and mentions_columbia and mentions_command_module and mentions_lunar_orbit):
        return False

    # These contiguous narration segments share one sentence. They need
    # distinct assets so the edit does not repeat the same CSM photograph.
    if re.search(r"\bcollins\b", segment) and re.search(r"\bpilotou\b", segment):
        primary = "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg"
        alternatives = [
            "File:Apollo 11 Mission image - View of Lunar Module separation from the Command Module (as11-44-6581).jpg",
            "File:Apollo 11 Lunar Module returning to CSM (AS11-44-6626).jpg",
            "File:AS11-44-6547.jpg",
        ]
        main_subject = "Apollo 11 Command and Service Modules Columbia in lunar orbit"
        environment = "lunar orbit above the Moon during the Apollo 11 landing mission"
        era = "20 July 1969"
        note = (
            "AS11-37-5445 documents the Apollo 11 Command and Service Modules in "
            "lunar orbit, photographed from the Lunar Module. The CSM is visible; "
            "Michael Collins is not asserted to be visible in this photograph."
        )
        shot_type = "wide"
    elif re.search(r"\bmodulo de comando\b", segment):
        primary = "File:Apollo 11 Command Service Module “Columbia” (CSM107) (51102281155).jpg"
        alternatives = [
            "File:Apollo 11 Command Module Columbia (NASM2016-04274).jpg",
            "File:Apollo 11 Command module Columbia.jpg",
            "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg",
        ]
        main_subject = "the historic Apollo 11 Command and Service Module Columbia spacecraft"
        environment = "documented display of the actual Apollo 11 Columbia command and service spacecraft"
        era = "Apollo 11 spacecraft, preserved as a historic artifact"
        note = (
            "This is the actual Apollo 11 Command and Service Module Columbia, shown "
            "as a preserved spacecraft artifact. It is not presented as an in-flight "
            "photograph or as proof that Collins is visible."
        )
        shot_type = "medium"
    elif re.search(r"\bservico columbia\b", segment):
        primary = "File:Apollo 11 Mission image - View of Lunar Module separation from the Command Module (as11-44-6581).jpg"
        alternatives = [
            "File:AS11-44-6623 (21513316868).jpg",
            "File:Apollo 11 Lunar Module returning to CSM (AS11-44-6626).jpg",
            "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg",
        ]
        main_subject = "Apollo 11 Lunar Module Eagle photographed from the Command Module in lunar orbit"
        environment = "lunar orbit during the separation of Eagle and Columbia"
        era = "20 July 1969"
        note = (
            "AS11-44-6581 shows the Lunar Module in landing configuration as "
            "photographed from the Command and Service Modules in lunar orbit. "
            "It establishes the orbital operation, not a portrait of Collins."
        )
        shot_type = "wide"
    elif re.search(r"\bda lua enquanto seus\b", segment):
        primary = "File:AS11-44-6547.jpg"
        alternatives = [
            "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg",
            "File:Apollo 11 Mission image - View of Lunar Module separation from the Command Module (as11-44-6581).jpg",
            "File:Apollo 11 Lunar Module returning to CSM (AS11-44-6626).jpg",
        ]
        main_subject = "Earthrise above the lunar horizon as viewed from Apollo 11 Columbia"
        environment = "lunar orbit above Mare Smythii, viewed from the Command Module"
        era = "20 July 1969"
        note = (
            "AS11-44-6547 is an Earthrise photograph taken from the Command Module "
            "Columbia during Apollo 11. It provides an orbital point of view; it "
            "does not depict Collins himself."
        )
        shot_type = "wide"
    elif re.search(r"\bcompanheiros estavam na superficie\b", segment):
        primary = "File:Apollo 11 Lunar Module returning to CSM (AS11-44-6626).jpg"
        alternatives = [
            "File:AS11-44-6623 (21513316868).jpg",
            "File:Apollo 11 Mission image - View of Lunar Module separation from the Command Module (as11-44-6581).jpg",
            "File:AS11-44-6547.jpg",
        ]
        main_subject = "Apollo 11 Lunar Module ascent stage returning to the Command Module Columbia"
        environment = "lunar orbit during the Eagle and Columbia rendezvous"
        era = "21 July 1969"
        note = (
            "AS11-44-6626 documents the Lunar Module ascent stage approaching the "
            "Command and Service Modules in lunar orbit. It illustrates the rendezvous "
            "while Collins remained with Columbia; Collins is not asserted to be visible."
        )
        shot_type = "wide"
    else:
        return False

    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Lunar orbit above the Moon"
    scene["era"] = era
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "environment"
    scene["shot_type"] = shot_type
    scene["visual_evidence_note"] = note
    scene["apollo_collins_orbit_visual_normalized"] = True
    return changed

def normalize_apollo_eagle_landing_time_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use a distinct lunar-module-on-surface visual for the Eagle landing timestamp."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    is_eagle_time_cue = (
        bool(re.search(r"\beagle\b", combined))
        and bool(re.search(r"\b(?:20 de julho|july 20|1969)\b", segment))
        and bool(re.search(r"\b(?:aluniss|lunar module|modulo lunar|landed)\b", combined))
    )
    if not is_eagle_time_cue:
        return False

    primary = "Apollo 11 Eagle lunar module on the Moon"
    alternatives = [
        "Apollo 11 Eagle lunar module landing gear",
        "Apollo 11 lunar module on lunar surface 1969",
        "Apollo 11 Eagle landing site",
    ]
    main_subject = "Apollo 11 Eagle lunar module resting on the lunar surface"
    environment = "lunar surface at the Apollo 11 landing site in July 1969"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Moon; Apollo 11 landing site"
    scene["era"] = "20 July 1969"
    scene["visual_context"] = primary
    scene["visual_mode"] = "environment"
    scene["shot_type"] = "wide"
    scene["visual_evidence_note"] = (
        "Show the Eagle lunar module on the Moon as a scene-setting view; "
        "do not imply the still depicts the exact landing timestamp."
    )
    scene["apollo_eagle_landing_visual_normalized"] = True
    return changed


def normalize_apollo_aldrin_followup_scene(scene: dict[str, Any], topic: str) -> bool:
    """Use an exact NARA photo of Aldrin on the Moon for the twenty-minute cue."""
    if "apollo 11" not in norm(topic):
        return False
    segment = norm(clean(scene.get("segment")))
    context = norm(clean(scene.get("visual_context")))
    combined = " ".join((segment, context, norm(clean(scene.get("main_subject")))))
    is_aldrin_followup = (
        bool(re.search(r"\b(?:vinte minutos|twenty minutes)\b", segment))
        and bool(re.search(r"\baldrin\b", combined))
        and bool(re.search(r"\b(?:armstrong|lunar|lua|moon|superficie|surface)\b", combined))
    )
    if not is_aldrin_followup:
        return False

    primary = (
        "File:AS11-40-5875 - Apollo 11 - Apollo 11 Mission image - "
        "Astronaut Edwin Aldrin salutes the U.S. flag that has been placed "
        "on the moon - NARA - 16685052.jpg"
    )
    alternatives = [
        "File:AS11-40-5874 - Apollo 11 - Apollo 11 Mission image - Astronaut Edwin Aldrin poses beside the U.S. flag that has been placed on the moon - NARA - 16685049.jpg",
        "File:AS11-40-5875 (21037481544).jpg",
        "File:Buzz Aldrin and the US flag on the Moon, AS11-40-5875.jpg",
    ]
    main_subject = "Buzz Aldrin saluting the U.S. flag on the lunar surface during Apollo 11"
    environment = "Apollo 11 lunar surface EVA at Tranquility Base with LM and footprints visible"
    changed = norm(clean(scene.get("query"))) != norm(primary)
    scene["query"] = primary
    scene["alt_queries"] = alternatives
    scene["main_subject"] = main_subject
    scene["environment"] = environment
    scene["location"] = "Tranquility Base, Moon"
    scene["era"] = "20 July 1969"
    scene["visual_context"] = main_subject
    scene["visual_mode"] = "human_context"
    scene["shot_type"] = "medium"
    scene["visual_evidence_note"] = (
        "NASA/NARA image AS11-40-5875 documents Edwin Aldrin saluting the U.S. "
        "flag on the lunar surface; the Lunar Module and astronaut footprints "
        "are visible. It is representative EVA context, not a frame from the "
        "exact twenty-minute interval in the narration."
    )
    scene["apollo_aldrin_followup_visual_normalized"] = True
    return changed

def build_visual_alternates(scene: dict[str, Any], topic: str) -> list[str]:
    """Add concise, source-grounded object searches for Commons-style catalogs."""
    context = norm(" ".join(
        clean(scene.get(key))
        for key in ("segment", "visual_context", "main_subject", "environment")
    ))
    topic_phrases = named_phrases(topic)
    anchor = topic_phrases[0] if topic_phrases else clean(topic)
    if not anchor:
        return []

    alternatives: list[str] = []
    lunar_module = bool(re.search(r"\bmodulo\s+lunar\b|\blunar\s+module\b", context))
    if lunar_module:
        craft = re.search(r"\b(eagle|columbia)\b", context)
        object_query = f"{anchor} lunar module"
        if craft:
            object_query += f" {craft.group(1).title()}"
        alternatives.append(object_query)

    moon_landing = (
        bool(re.search(r"\b(?:lua|moon|lunar)\b", context))
        and bool(re.search(r"\b(?:pouso|pousaram|aluniss\w*|pisar|pisou|landing)\b", context))
    )
    if moon_landing:
        alternatives.append(f"{anchor} moon landing")

    if re.search(r"\b(?:armstrong|buzz aldrin)\b", context) and re.search(
        r"\b(?:pisar|pisou|primeiro humano|surface|superficie|moonwalk)\b", context
    ):
        alternatives.append(f"{anchor} Armstrong moonwalk")

    if re.search(r"\b(?:amostras|samples|coletaram|collected|rochas|rocks)\b", context):
        alternatives.append(f"{anchor} lunar rock samples")
        alternatives.append(f"{anchor} astronauts moonwalk")

    command_module = bool(re.search(r"\bmodulo de comando\b|\bcommand module\b", context))
    if command_module:
        craft = "Columbia" if re.search(r"\bcolumbia\b", context) else ""
        object_query = f"{anchor} command module"
        if craft:
            object_query += f" {craft}"
        alternatives.append(object_query)

    if re.search(r"\bmichael collins\b", context):
        alternatives.append(f"{anchor} Michael Collins Columbia")

    if re.search(r"\bsaturno\s+v\b|\bsaturn\s+v\b", context):
        alternatives.append(f"{anchor} Saturn V rocket")

    if re.search(r"\bcorrida espacial\b|\bspace race\b", context):
        alternatives.append(f"{anchor} Space Race")

    output: list[str] = []
    seen: set[str] = set()
    for item in alternatives:
        key = norm(item)
        if key and key not in seen:
            output.append(item)
            seen.add(key)
    return output[:3]


def is_generic(query: str) -> bool:
    q = norm(query)
    if not q:
        return True
    if q in GENERIC_MARKERS:
        return True
    if "documentary visual context" in q:
        return True
    meaningful = [x for x in re.findall(r"[a-z0-9]+", q) if x not in {"documentary","visual","context","scene","archival","archive"}]
    return len(meaningful) < 2

def build_query(scene: dict[str, Any], topic: str, extra_skip: int = 0) -> str:
    terms = salient(scene, topic)
    topic_phrases = named_phrases(topic)
    topic_anchor = topic_phrases[0] if topic_phrases else ""
    if topic_anchor:
        remaining = [item for item in terms if norm(item) != norm(topic_anchor)]
        if extra_skip and remaining:
            offset = extra_skip % len(remaining)
            remaining = remaining[offset:] + remaining[:offset]
        terms = [topic_anchor, *remaining]
    elif extra_skip and len(terms) > extra_skip:
        terms = terms[extra_skip:] + terms[:extra_skip]
    core = terms[:6]
    while len(core) < 3:
        filler = ["historical", "documentary", "archive"]
        candidate = filler[len(core) % len(filler)]
        if candidate not in core:
            core.append(candidate)
        else:
            core.append("evidence")
    suffix = ["documentary", "archive"]
    output: list[str] = []
    for term in core + suffix:
        key = norm(term)
        if key and key not in {norm(x) for x in output}:
            output.append(term)
    return " ".join(output[:9])

def main() -> int:
    if not SID:
        print("VISUAL_QUERY_GUARD=BLOCK short_id_empty")
        return 1
    try:
        data = load()
    except Exception as exc:
        print(f"VISUAL_QUERY_GUARD=BLOCK {type(exc).__name__}:{exc}")
        return 1
    scenes = data["scenes"]
    expected = max(1, len(scenes))
    topic = topic_text()
    cta_scenes: set[int] = set()
    special_visual_scenes: set[int] = set()
    for scene_index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            continue
        if normalize_cta_closing_visual(scene, topic):
            cta_scenes.add(scene_index)
        elif normalize_apollo_opening_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_surface_step_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_first_step_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_sample_mass_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_sample_return_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_eagle_landing_time_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_aldrin_followup_scene(scene, topic):
            special_visual_scenes.add(scene_index)
        elif normalize_apollo_collins_orbit_scene(scene, topic):
            special_visual_scenes.add(scene_index)
    counts = Counter(norm(scene.get("query")) for scene in scenes)
    changed: list[int] = sorted(cta_scenes)
    reasons: dict[str, list[int]] = {
        "generic": [],
        "repeated": [],
        "cta": sorted(cta_scenes),
        "topic_visual": sorted(special_visual_scenes),
    }
    used: Counter[str] = Counter()

    for idx, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            print(f"VISUAL_QUERY_GUARD=BLOCK invalid_scene:{idx}")
            return 1
        old = clean(scene.get("query"))
        key = norm(old)
        if idx in cta_scenes or idx in special_visual_scenes:
            changed.append(idx) if idx in special_visual_scenes else None
            used[key] += 1
            continue
        generic = is_generic(old)
        repeated = bool(key) and counts[key] >= 3
        if generic:
            reasons["generic"].append(idx)
        if repeated:
            reasons["repeated"].append(idx)
        if generic or repeated:
            candidate = build_query(scene, topic, extra_skip=(idx - 1) % 3)
            ckey = norm(candidate)
            if used[ckey] >= 2:
                candidate = build_query(scene, topic, extra_skip=idx % 5)
                ckey = norm(candidate)
            scene["query"] = candidate
            alts = scene.get("alt_queries") if isinstance(scene.get("alt_queries"), list) else []
            alt_values = [clean(x) for x in alts if clean(x) and norm(x) != norm(old)]
            derived = [
                *build_visual_alternates(scene, topic),
                build_query(scene, topic, extra_skip=1),
                build_query(scene, topic, extra_skip=2),
            ]
            merged: list[str] = []
            seen_alt: set[str] = set()
            for value in derived + alt_values:
                n = norm(value)
                if value and n and n != norm(candidate) and n not in seen_alt:
                    seen_alt.add(n)
                    merged.append(value)
            scene["alt_queries"] = merged[:3]
            scene["query_guard_repaired"] = True
            scene["query_guard_previous"] = old
            changed.append(idx)
            used[ckey] += 1
        else:
            used[key] += 1

    final_counts = Counter(norm(scene.get("query")) for scene in scenes)
    remaining_generic = [i for i, s in enumerate(scenes, 1) if is_generic(clean(s.get("query")))]
    over_repeated = {q: c for q, c in final_counts.items() if q and c >= 3}
    status = "BLOCK" if remaining_generic or over_repeated else ("REPAIRED" if changed else "PASS")
    data["scenes"] = scenes
    if status != "BLOCK":
        atomic(MAP, data)
    report = {
        "short_id": SID,
        "version": "VISUAL_QUERY_GUARD_1.0",
        "status": status,
        "scene_count": expected,
        "changed_scenes": changed,
        "reasons": reasons,
        "remaining_generic": remaining_generic,
        "over_repeated_queries": over_repeated,
        "queries": [{"scene": i, "query": clean(s.get("query"))} for i, s in enumerate(scenes, 1)],
    }
    atomic(REPORT, report)
    print(
        f"VISUAL_QUERY_GUARD={status} changed={len(changed)}/{expected} "
        f"generic_left={len(remaining_generic)} repeated_left={len(over_repeated)}"
    )
    return 0 if status in {"PASS", "REPAIRED"} else 1

if __name__ == "__main__":
    raise SystemExit(main())
