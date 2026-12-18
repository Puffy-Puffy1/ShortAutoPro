import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from media_provider_router_v2 import MediaProviderRouterV2, _query_variants
from media_validator_v2 import validate
from media_must_verifier import verified_must
import media_engine_v2
import render_engine_v2

class FakeProvider:
    def __init__(self,name,candidates): self.name=name; self.candidates=candidates
    def search(self,query,must,avoid,**kwargs): return list(self.candidates)



def write_cached_asset_sidecar(sidecar, asset, scene, short_id, scene_number):
    """Create a cache fixture bound to the exact visual scene contract."""
    record = {
        "checksum_sha256": media_engine_v2.sha256(asset),
        "query_relevance": {
            "ok": True,
            "matched_terms": ["test"],
            "matched_count": 1,
            "query_term_count": 1,
            "required_terms": 1,
            "ratio": 1.0,
        },
        "scene_contract_fingerprint": media_engine_v2._scene_contract_fingerprint(scene),
        "must_total": len(scene.get("must_have") or []),
        "validated": True,
        "short_id": short_id,
        "scene_number": scene_number,
    }
    sidecar.write_text(json.dumps(record), encoding="utf-8")

class AcquisitionV2Tests(unittest.TestCase):
    def test_mary_celeste_discovery_scene_targets_documented_commons_engraving(self):
        scene = {
            "query": "abandoned nineteenth century sailing brig ship drifting at sea",
            "segment": "Um navio foi encontrado perfeitamente navegável no oceano mas sem",
            "visual_mode": "transport",
            "shot_type": "wide",
            "must_have": [],
            "avoid": ["wrong person", "unrelated event"],
        }
        result = media_engine_v2._normalize_mary_celeste_abandoned_ship_visual_query(
            scene, "O mistério do navio Mary Celeste"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Mary Celeste engraving")
        self.assertEqual(scene["must_have"], ["ship", "Mary Celeste"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertEqual(scene["visual_mode"], "transport")
        self.assertEqual(scene["shot_type"], "wide")
        self.assertEqual(
            scene["main_subject"],
            "Mary Celeste brigantine (historical engraving)",
        )
        self.assertEqual(
            scene["era"],
            "1870–1890 retrospective engraving related to the 1872 Mary Celeste case",
        )
        self.assertIn("1870–1890", scene["visual_evidence_note"])
        self.assertIn("not a photograph", scene["visual_evidence_note"])
        self.assertIn("not a photograph", scene["visual_evidence_note"])
        self.assertIn(
            "public-domain historical engraving of the Mary Celeste",
            scene["preferred_visuals"],
        )

    def test_mary_celeste_discovery_normalization_is_scoped_to_topic_and_scene(self):
        scene = {
            "query": "abandoned nineteenth century sailing brig ship drifting at sea",
            "segment": "O capitão e sua família desapareceram sem deixar vestígios.",
            "visual_mode": "transport",
            "must_have": [],
        }
        result = media_engine_v2._normalize_mary_celeste_abandoned_ship_visual_query(
            scene, "histórias de navios abandonados"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "abandoned nineteenth century sailing brig ship drifting at sea",
        )
        self.assertEqual(scene["must_have"], [])

    def test_mary_celeste_ship_requirement_is_proved_by_commons_asset_metadata(self):
        result = verified_must(
            {
                "title": "Mary Celeste engraving.jpg",
                "description": "Engraving of the Mary Celeste.",
                "tags": ["Mary Celeste (ship, 1861)"],
            },
            {"must_have": ["ship", "Mary Celeste"]},
        )
        self.assertEqual(result["hits"], 2)
        self.assertEqual(result["missing"], [])

    def test_dyatlov_february_1959_date_scene_targets_official_case_record(self):
        scene = {
            "query": "vintage 1959 calendar page showing February",
            "segment": "na noite de 2 de fevereiro de 1959.",
            "visual_mode": "document",
            "shot_type": "closeup",
            "main_subject": "vintage calendar",
            "must_have": ["calendar"],
            "avoid": ["modern", "digital"],
        }
        result = media_engine_v2._normalize_dyatlov_february_date_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Dyatlov.Volume 1.Page 1")
        self.assertEqual(scene["must_have"], ["criminal case record"])
        self.assertEqual(scene["avoid"], ["modern", "digital"])
        self.assertEqual(scene["visual_mode"], "document")
        self.assertEqual(scene["main_subject"], "official 1959 Dyatlov criminal case-opening record")
        self.assertEqual(scene["era"], "1959")
        self.assertIn(
            "not a calendar or the incident date itself",
            scene["preferred_visuals"][0],
        )

    def test_dyatlov_february_date_scene_handles_date_split_between_query_and_narration(self):
        scene = {
            "query": "soviet calendar page february 1959 vintage document",
            "segment": "antiga União Soviética na noite de 2 de fevereiro de",
            "visual_mode": "document",
            "must_have": ["calendar"],
        }
        result = media_engine_v2._normalize_dyatlov_february_date_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Dyatlov.Volume 1.Page 1")
        self.assertEqual(scene["must_have"], ["criminal case record"])
        self.assertIn("Wikimedia Commons scan", scene["visual_evidence_note"])
        self.assertIn("not a contemporaneous calendar page", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_DATE_SCENE_USES_OFFICIAL_1959_CASE_RECORD_NOT_INACCURATE_CALENDAR",
        )

    def test_dyatlov_february_date_normalization_is_scoped_to_topic_and_date(self):
        scene = {
            "query": "vintage 1959 calendar page showing February",
            "segment": "na noite de 2 de fevereiro de 1959.",
            "visual_mode": "document",
            "must_have": ["calendar"],
        }
        result = media_engine_v2._normalize_dyatlov_february_date_visual_query(
            scene, "história de outro incidente histórico"
        )
        self.assertIsNone(result)
        self.assertEqual(scene["query"], "vintage 1959 calendar page showing February")
        self.assertEqual(scene["must_have"], ["calendar"])

        other_date = {
            "query": "vintage 1959 calendar page showing February",
            "segment": "No início de 1959, os investigadores abriram o arquivo.",
            "visual_mode": "document",
            "must_have": ["calendar"],
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_february_date_visual_query(
                other_date, "Incidente do Passo Dyatlov"
            )
        )
        self.assertEqual(other_date["must_have"], ["calendar"])

    def test_dyatlov_case_record_must_is_proved_by_commons_asset_metadata(self):
        result = verified_must(
            {
                "title": "Dyatlov.Volume 1.Page 1.jpg",
                "description": (
                    "Decision on the initiation of a criminal case on the occasion "
                    "of the Dyatlov Pass incident"
                ),
                "tags": ["Dyatlov Pass incident"],
            },
            {"must_have": ["criminal case record"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_dyatlov_cut_tent_search_targets_documented_archival_photo(self):
        scene = {
            "query": "group of skiers inside old canvas tent",
            "segment": "Nove esquiadores rasgaram suas próprias barracas por dentro",
            "must_have": ["tent"],
            "avoid": ["modern nylon tent", "futuristic gear"],
        }
        result = media_engine_v2._normalize_dyatlov_tent_visual_query(
            scene, "mistérios históricos: Dyatlov Pass, 1959"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "51906843848")
        self.assertEqual(
            scene["alt_queries"],
            [
                "Petr Bartolomey 51906843848",
                "January 1958 Subpolar Ural expedition tent on skis Petr Bartolomey",
            ],
        )
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("not the recovered Dyatlov tent", scene["visual_evidence_note"])
        self.assertIn("not a photograph of the act of cutting", scene["visual_evidence_note"])
        self.assertEqual(scene["era"], "January 1958")
        self.assertEqual(scene["visual_mode"], "human_context")
        self.assertEqual(scene["must_have"], ["ski equipment", "tent"])
        self.assertEqual(scene["avoid"], ["modern nylon tent", "futuristic gear"])

    def test_dyatlov_tent_search_normalization_does_not_apply_to_other_topics(self):
        scene = {
            "query": "group of skiers inside old canvas tent",
            "segment": "Nove esquiadores rasgaram suas próprias barracas por dentro",
            "must_have": ["tent"],
        }
        result = media_engine_v2._normalize_dyatlov_tent_visual_query(
            scene, "winter camping history"
        )
        self.assertIsNone(result)
        self.assertEqual(scene["query"], "group of skiers inside old canvas tent")

    def test_dyatlov_named_leader_scene_uses_archival_igor_dyatlov_portrait(self):
        scene = {
            "query": "vintage mountaineering expedition equipment 1950s compass notebook",
            "segment": "nome do líder do grupo Igor Dyatlov A ausência de",
            "visual_mode": "evidence",
            "must_have": [],
            "avoid": ["wrong person", "unrelated event"],
        }
        result = media_engine_v2._normalize_dyatlov_leader_portrait(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(
            scene["query"],
            "Поход на Приполярный Урал (январь 1958 года) - 51906749096.jpg",
        )
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Поход на Приполярный Урал (январь 1958 года) - 51906749096.jpg",
        )
        self.assertIn("Igor Dyatlov", scene["visual_evidence_note"])
        self.assertIn("Petr Bartolomey", scene["visual_evidence_note"])
        self.assertIn("January 1958", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("not a group photograph", scene["visual_evidence_note"])
        self.assertIn("not a photograph taken during the January–February 1959 expedition", scene["visual_evidence_note"])
        self.assertEqual(scene["shot_type"], "portrait")
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_NAMED_LEADER_SCENE_USES_ATTRIBUTED_JANUARY_1958_PORTRAIT",
        )

    def test_named_dyatlov_portrait_normalization_is_scoped_to_the_dyatlov_topic(self):
        scene = {
            "query": "vintage mountaineering expedition equipment 1950s compass notebook",
            "segment": "nome do líder do grupo Igor Dyatlov A ausência de",
            "visual_mode": "evidence",
        }
        result = media_engine_v2._normalize_dyatlov_leader_portrait(
            scene, "generic mountaineering documentary"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "vintage mountaineering expedition equipment 1950s compass notebook",
        )

    def test_dyatlov_skiers_scene_uses_near_period_attributed_soviet_skiing_photo(self):
        scene = {
            "query": "vintage soviet ski equipment wood skis and poles",
            "segment": "morte de nove esquiadores ao norte dos montes Urais na",
            "visual_mode": "object",
            "must_have": [],
            "avoid": ["wrong person", "unrelated event"],
        }
        result = media_engine_v2._normalize_dyatlov_soviet_ski_context(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Skiing 1960.jpg")
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Skiing 1960.jpg",
        )
        self.assertIn("vovatula", scene["visual_evidence_note"])
        self.assertIn("CC0 1.0", scene["visual_evidence_note"])
        self.assertIn("4 May 2022", scene["visual_evidence_note"])
        self.assertIn("circa 1960", scene["visual_evidence_note"])
        self.assertIn("not a photograph of the Dyatlov group", scene["visual_evidence_note"])
        self.assertIn("not a photograph of the 1959 expedition", scene["visual_evidence_note"])
        self.assertIn("Soviet Union", scene["location"])
        self.assertIn("not an image of the 1959 expedition", scene["era"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_SKI_SCENE_USES_ATTRIBUTED_1960_SOVIET_SKIING_PHOTO",
        )

    def test_ski_equipment_scene_does_not_inherit_dyatlov_context_for_other_topics(self):
        scene = {
            "query": "vintage soviet ski equipment wood skis and poles",
            "segment": "morte de nove esquiadores ao norte dos montes Urais na",
            "visual_mode": "object",
        }
        result = media_engine_v2._normalize_dyatlov_soviet_ski_context(
            scene, "generic winter sports documentary"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "vintage soviet ski equipment wood skis and poles",
        )

    def test_dyatlov_soviet_union_scene_uses_documented_republics_map(self):
        scene = {
            "query": "historical soviet winter landscape photography 1950s high contrast map light background clear readable labels",
            "segment": "na antiga União Soviética,",
            "visual_mode": "map_context",
            "shot_type": "medium",
            "must_have": [],
            "avoid": ["neon", "skyscraper"],
        }
        result = media_engine_v2._normalize_dyatlov_soviet_union_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Soviet Union Map.png")
        self.assertEqual(scene["must_have"], ["map"])
        self.assertEqual(scene["visual_mode"], "map_context")
        self.assertEqual(scene["shot_type"], "overhead")
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Soviet Union Map.png",
        )
        self.assertIn("Morwen", scene["visual_evidence_note"])
        self.assertIn("Aris Katsaris", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 3.0", scene["visual_evidence_note"])
        self.assertIn("not a contemporaneous 1959 archival map", scene["visual_evidence_note"])
        self.assertIn("does not locate the Dyatlov Pass", scene["visual_evidence_note"])
        self.assertIn("former soviet union", scene["location"].casefold())
        self.assertEqual(
            result["reason"],
            "DYATLOV_SOVIET_UNION_SCENE_USES_ATTRIBUTED_USSR_REPUBLICS_MAP",
        )

    def test_soviet_union_map_normalization_is_scoped_to_dyatlov_map_scenes(self):
        scene = {
            "query": "historical soviet winter landscape photography 1950s",
            "segment": "na antiga União Soviética,",
            "visual_mode": "map_context",
        }
        result = media_engine_v2._normalize_dyatlov_soviet_union_map_visual_query(
            scene, "documentário histórico geral"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "historical soviet winter landscape photography 1950s",
        )

    def test_dyatlov_portuguese_and_russian_pass_name_selects_incident_map_in_evidence_scene(self):
        scene = {
            "query": "old soviet expedition map with handwritten notes route",
            "segment": "ocorreu é chamado de Passo Dyatlov Перевал Дятлова baseado no",
            "visual_mode": "evidence",
            "must_have": [],
            "avoid": ["wrong person", "unrelated event"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 2.svg",
        )
        self.assertEqual(
            scene["alt_queries"],
            [
                "File:Dyatlov pass incident accurate fancy map 2.svg",
                "Dyatlov pass incident accurate fancy map 2",
            ],
        )
        self.assertEqual(scene["must_have"], ["map", "dyatlov"])
        self.assertIn("Merikanto", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("Tent, Cedar and Ravine", scene["visual_evidence_note"])
        self.assertIn("not a 1959 archival record", scene["era"])
        self.assertEqual(scene["location"], "Kholat Syakhl and Dyatlov Pass area, Northern Urals, Russia")
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_DETAILED_COMMONS_MAP",
        )

    def test_soviet_expedition_map_request_without_dyatlov_location_stays_unmodified(self):
        scene = {
            "query": "old soviet expedition map with handwritten notes route",
            "segment": "based on an old handwritten expedition route",
            "visual_mode": "evidence",
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "another historical expedition"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "old soviet expedition map with handwritten notes route",
        )

    def test_dyatlov_ural_map_targets_event_specific_topographic_map(self):
        scene = {
            "query": "vintage 1959 map of ural mountains region high contrast map",
            "segment": "Montanha dos Mortos nos Montes Urais em 1959",
            "visual_mode": "map_context",
            "must_have": ["mountain"],
            "avoid": ["city", "modern cars"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "O Caso Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 1.svg",
        )
        self.assertEqual(scene["must_have"], ["map", "dyatlov"])
        self.assertEqual(scene["avoid"], ["city", "modern cars"])

    def test_dyatlov_truncated_mixed_script_kholat_scene_uses_distinct_southern_ural_photo(self):
        scene = {
            "query": "mansi indigenous carved wooden symbol winter forest",
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "visual_mode": "abstract_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Ural Mountains Winter woods (31809134610).jpg")
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("not an image of Mansi carved symbols", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("Baysakalovo", scene["location"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_TRUNCATED_KHOLAT_SCENE_USES_DISTINCT_ATTRIBUTED_SOUTHERN_URAL_PHOTO",
        )

    def test_dyatlov_named_kholat_scene_uses_licensed_northern_ural_regional_photo(self):
        scene = {
            "query": "Kholat Syakhl mountain slope under heavy snow storm",
            "segment": "Na encosta de Kholat Syakhl durante o inverno.",
            "visual_mode": "location",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Зимний уральский лес.jpg")
        self.assertEqual(scene["era"], "6 January 2022; modern regional scenery, not the 1959 expedition")
        self.assertIn("Mount Shudya-Pendysh", scene["visual_evidence_note"])
        self.assertIn("Dendaris", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_KHOLAT_SCENE_USES_ATTRIBUTED_NORTHERN_URAL_REGIONAL_PHOTO",
        )

    def test_dyatlov_mansi_night_forest_scene_uses_attributed_south_ural_photo(self):
        scene = {
            "query": "dark winter forest pine trees silhouette snow night",
            "segment": "mansi significa Montanha dos Mortos A ausência de testemunhas e",
            "visual_mode": "abstract_context",
            "must_have": [],
            "avoid": ["modern cars"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(
            scene["query"],
            "Ural Mountains Winter woods (32146194856).jpg",
        )
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Ural Mountains Winter woods (32146194856).jpg",
        )
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("Southern Urals", scene["location"])
        self.assertIn("daytime winter-woods photograph", scene["visual_evidence_note"])
        self.assertIn("the night of 2 February 1959", scene["visual_evidence_note"])
        self.assertIn("not a 1959 archival photograph", scene["era"])
        self.assertEqual(scene["avoid"], ["modern cars"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_NIGHT_CONTEXT_USES_DISTINCT_ATTRIBUTED_URAL_WINTER_WOODS_PHOTO",
        )

    def test_night_winter_forest_does_not_inherit_urals_outside_dyatlov_topic(self):
        scene = {
            "query": "dark winter forest pine trees silhouette snow night",
            "segment": "mansi significa Montanha dos Mortos A ausência de testemunhas e",
            "visual_mode": "abstract_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "generic winter forest documentary"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "dark winter forest pine trees silhouette snow night",
        )

    def test_dyatlov_winter_photo_softens_only_low_confidence_summer_avoid(self):
        scene = {
            "query": "remote Ural mountains snowy slope winter",
            "segment": "A região norte dos Urais tem encostas cobertas de neve.",
            "visual_mode": "environment",
            "avoid": ["city", "summer"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["avoid"], ["city"])
        self.assertTrue(
            any("seasonal preference" in item.casefold() for item in scene["preferred_visuals"])
        )
        self.assertIn("CC BY 2.0", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_CONTEXT_USES_ATTRIBUTED_PREPOLAR_URALS_LANDSCAPE",
        )

    def test_dyatlov_memorial_scene_uses_public_domain_group_grave_metadata(self):
        scene = {
            "query": "memorial cross in snow mountain",
            "segment": "foi um acontecimento que resultou na morte de nove esquiadores",
            "visual_mode": "evidence",
            "must_have": ["cross"],
            "avoid": ["happy people"],
        }
        result = media_engine_v2._normalize_dyatlov_memorial_cross_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Фото членов тургруппы Игоря Дятлова.jpg")
        self.assertEqual(scene["must_have"], [])
        self.assertIn("Dmitry Nikishin", scene["visual_evidence_note"])
        self.assertIn("released by the author into the public domain", scene["visual_evidence_note"])
        self.assertIn("not a cross", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["happy people"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_MEMORIAL_SCENE_USES_IDENTIFIED_PUBLIC_DOMAIN_GROUP_GRAVE_PHOTO",
        )

    def test_dyatlov_mansi_written_language_scene_uses_licensed_wiktionary_header(self):
        scene = {
            "query": "handwritten Mansi indigenous script translation sign",
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "visual_mode": "abstract_context",
        }
        result = media_engine_v2._normalize_dyatlov_mansi_language_text_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Mansi Wiktionary.png")
        self.assertIn("Ewithu", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("not a sign at Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("does not prove the etymology", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_MANSI_SCENE_USES_ATTRIBUTED_CONTEMPORARY_WRITTEN_LANGUAGE_SAMPLE",
        )

    def test_dyatlov_pass_ridge_scene_uses_visually_verified_zyuratkul_winter_photo(self):
        scene = {
            "query": "windswept mountain pass ridge covered in deep snow",
            "segment": "Mortos Desde então o passo de montanha onde o incidente",
            "visual_mode": "location",
            "must_have": [],
            "avoid": ["wrong person", "unrelated event"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Зимний Зюраткуль.jpg")
        self.assertEqual(scene["alt_queries"][0], "File:Зимний Зюраткуль.jpg")
        self.assertIn("Anastasia", scene["visual_evidence_note"])
        self.assertIn("Nastesha", scene["visual_evidence_note"])
        self.assertIn("24 December 2020", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("snow-covered rocky ridge", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("the Dyatlov Pass", scene["location"])
        self.assertIn("not a 1959 archival image", scene["era"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_PASS_SCENE_USES_VISUALLY_VERIFIED_ZYURATKUL_WINTER_RIDGE_PHOTO",
        )

    def test_pass_ridge_scene_does_not_inherit_urals_outside_dyatlov_topic(self):
        scene = {
            "query": "windswept mountain pass ridge covered in deep snow",
            "segment": "Mortos Desde então o passo de montanha onde o incidente",
            "visual_mode": "location",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "generic winter hiking documentary"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "windswept mountain pass ridge covered in deep snow",
        )

    def test_dyatlov_mansi_mountain_of_dead_scene_uses_licensed_prepolar_ural_context(self):
        scene = {
            "query": "bleak desolate snowy Ural mountain peak winter wind",
            "segment": "mansi significa Montanha dos Mortos O passo de montanha",
            "visual_mode": "abstract_context",
            "avoid": ["wrong person", "unrelated event", "summer"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Приполярный Урал зимой.jpg")
        self.assertIn("Aysa t", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertTrue(any("seasonal preference" in x.casefold() for x in scene["preferred_visuals"]))
        self.assertEqual(
            result["reason"],
            "DYATLOV_MANSI_MOUNTAIN_OF_DEAD_SCENE_USES_ATTRIBUTED_PREPOLAR_URAL_PHOTO",
        )


        scene = {
            "query": "vintage map of the Ural mountains",
            "segment": "A map of the Ural region",
            "visual_mode": "map_context",
            "must_have": ["mountain"],
            "avoid": ["city"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "geography of Russia"
        )
        self.assertIsNone(result)
        self.assertEqual(scene["query"], "vintage map of the Ural mountains")
        self.assertEqual(scene["must_have"], ["mountain"])
        self.assertEqual(scene["avoid"], ["city"])

    def test_dyatlov_map_requirement_is_proved_by_commons_asset_metadata(self):
        scene = {
            "query": "vintage map of northern Ural mountains Soviet Union",
            "segment": "de nove pessoas ao norte dos montes Urais",
            "visual_mode": "map_context",
            "must_have": [],
            "avoid": [],
        }
        media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "O Caso Dyatlov"
        )
        expected_musts = scene["must_have"]
        self.assertEqual(expected_musts, ["map", "dyatlov"])
        result = verified_must(
            {
                "title": "Dyatlov pass incident accurate fancy map 2.svg",
                "description": "Map of Dyatlov pass incident 1959 in the Ural mountains",
                "tags": ["Dyatlov Pass incident"],
            },
            {"must_have": expected_musts},
        )
        self.assertEqual(result["hits"], 2)
        self.assertEqual(result["missing"], [])

        unrelated_map = verified_must(
            {
                "title": "Antique Map of Classical City of Sparta.jpg",
                "description": "Historical map of the ancient Greek city of Sparta",
            },
            {"must_have": expected_musts},
        )
        self.assertEqual(unrelated_map["hits"], 1)
        self.assertEqual(unrelated_map["missing"], ["dyatlov"])

    def test_dyatlov_speculation_scene_targets_local_winter_river_context(self):
        scene = {
            "query": "mysterious dark shadows Ural mountain snow winter night",
            "segment": "O caso gera intensas especulações.",
            "visual_mode": "abstract_context",
            "shot_type": "closeup",
            "must_have": [],
            "avoid": ["bright colors"],
        }
        result = media_engine_v2._normalize_dyatlov_speculation_visual_query(
            scene, "O mistério dos corpos do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Ауспия 2015")
        self.assertEqual(scene["must_have"], ["river"])
        self.assertEqual(scene["avoid"], ["bright colors"])
        self.assertEqual(scene["visual_mode"], "location")
        self.assertEqual(scene["shot_type"], "wide")
        self.assertIn("Auspiya River", scene["location"])
        self.assertIn(
            "2015 contextual location photograph, not archival evidence of the 1959 event",
            scene["preferred_visuals"],
        )

    def test_dyatlov_speculation_visual_normalization_is_scoped_to_dyatlov(self):
        scene = {
            "query": "mysterious dark shadows Ural mountain snow winter night",
            "segment": "O caso gera intensas especulações.",
            "visual_mode": "abstract_context",
            "must_have": [],
        }
        result = media_engine_v2._normalize_dyatlov_speculation_visual_query(
            scene, "mistérios das montanhas do Himalaia"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "mysterious dark shadows Ural mountain snow winter night",
        )
        self.assertEqual(scene["must_have"], [])

    def test_dyatlov_river_requirement_is_proved_by_commons_asset_metadata(self):
        result = verified_must(
            {
                "title": "Ауспия 2015.JPG",
                "description": "Auspiya River in the Dyatlov Pass area, winter location photograph",
                "tags": ["Auspiya River", "Dyatlov Pass incident"],
            },
            {"must_have": ["river"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_elisa_lam_cecil_facade_targets_identified_commons_photo(self):
        scene = {
            "query": "Cecil Hotel building facade Los Angeles street view",
            "segment": "após reclamações.",
            "must_have": ["building"],
            "avoid": ["person"],
        }
        result = media_engine_v2._normalize_cecil_hotel_exterior_visual_query(
            scene, "A estranha morte de Elisa Lam no Hotel Cecil"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Hotel Cecil Room Rate Sign by Alvarenga")
        self.assertEqual(scene["must_have"], ["hotel"])
        self.assertEqual(scene["avoid"], ["person"])

    def test_cecil_facade_normalization_is_scoped_to_elisa_lam_case(self):
        scene = {
            "query": "Cecil Hotel building facade Los Angeles street view",
            "segment": "hotel exterior street view",
            "must_have": ["building"],
            "avoid": ["person"],
        }
        result = media_engine_v2._normalize_cecil_hotel_exterior_visual_query(
            scene, "historic hotels in downtown Los Angeles"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "Cecil Hotel building facade Los Angeles street view",
        )
        self.assertEqual(scene["must_have"], ["building"])
        self.assertEqual(scene["avoid"], ["person"])

    def test_cecil_hotel_must_is_supported_by_named_commons_asset_metadata(self):
        result = verified_must(
            {
                "title": "Hotel Cecil Room Rate Sign by Alvarenga.jpg",
                "description": "Photograph of the Los Angeles Cecil Hotel. Historic room rate advertisement visible.",
                "tags": ["Cecil Hotel (Los Angeles)"],
            },
            {"must_have": ["hotel"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_canvas_tent_must_accepts_asset_metadata_for_tent(self):
        result = verified_must(
            {"title": "A damaged camping tent in a snowy field", "description": "snowfall"},
            {"must_have": ["canvas tent", "snow"]},
        )
        self.assertEqual(result["hits"], 2)
        self.assertEqual(result["missing"], [])

    def test_train_must_accepts_asset_metadata_for_locomotive(self):
        result = verified_must(
            {"title": "Soviet steam locomotive in winter", "description": "railway transport"},
            {"must_have": ["train"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_topographic_map_retrieval_aliases_are_bounded_and_used(self):
        variants = _query_variants(
            "topographic map of Dyatlov Pass Kholat Syakhl Ural mountains",
            ["topographic map"],
        )
        self.assertLessEqual(len(variants), 8)
        self.assertIn("contour map", variants)
        self.assertIn("relief map", variants)

    def test_topographic_map_must_accepts_specific_map_metadata(self):
        result = verified_must(
            {"title": "Topographical contour map of the Ural Mountains"},
            {"must_have": ["topographic map"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_topographic_map_must_does_not_accept_search_query_as_evidence(self):
        result = verified_must(
            {"title": "Winter landscape of the Ural Mountains", "query": "topographic map"},
            {"must_have": ["topographic map"]},
        )
        self.assertEqual(result["hits"], 0)
        self.assertEqual(result["missing"], ["topographic map"])

    def test_train_must_does_not_accept_search_query_as_evidence(self):
        result = verified_must(
            {"title": "Snowy mountain expedition", "query": "Soviet train in winter"},
            {"must_have": ["train"]},
        )
        self.assertEqual(result["hits"], 0)
        self.assertEqual(result["missing"], ["train"])

    def test_vintage_ski_equipment_requires_both_era_and_object_evidence(self):
        result = verified_must(
            {"title": "Wooden skis from a vintage expedition"},
            {"must_have": ["vintage", "ski equipment"]},
        )
        self.assertEqual(result["hits"], 2)
        self.assertEqual(result["missing"], [])

    def test_vintage_ski_equipment_rejects_query_only_and_modern_object_metadata(self):
        result = verified_must(
            {
                "title": "Snow-covered mountain expedition",
                "query": "vintage ski equipment and wooden skis",
            },
            {"must_have": ["vintage", "ski equipment"]},
        )
        self.assertEqual(result["hits"], 0)
        self.assertEqual(result["missing"], ["vintage", "ski equipment"])

    def test_manuscript_must_accepts_asset_metadata_alias(self):
        result = verified_must(
            {"title": "15th-century illuminated manuscript leaf"},
            {"must_have": ["manuscript"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], [])

    def test_manuscript_must_does_not_accept_search_query_as_evidence(self):
        result = verified_must(
            {"title": "Old parchment page", "query": "medieval manuscript"},
            {"must_have": ["manuscript"]},
        )
        self.assertEqual(result["hits"], 0)
        self.assertEqual(result["missing"], ["manuscript"])

    def test_canvas_tent_must_does_not_accept_search_query_as_evidence(self):
        result = verified_must(
            {"title": "A snowy landscape in the mountains", "query": "canvas tent in snow"},
            {"must_have": ["canvas tent", "snow"]},
        )
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["missing"], ["canvas tent"])

    def test_router_retries_bounded_query_when_provider_returns_empty(self):
        class QuerySensitiveProvider:
            name = "test"
            def __init__(self):
                self.queries = []
            def search(self, query, must, avoid, **kwargs):
                self.queries.append(query)
                if query == "very long overly specific maritime documentary visual query":
                    return []
                return [{
                    "fonte": "test",
                    "tipo": "image",
                    "id": "fallback-1",
                    "url": "https://example.invalid/fallback.jpg",
                    "descricao": "maritime ship",
                    "must_hits": 1,
                    "avoid_hits": 0,
                    "score": 60,
                }]
        provider = QuerySensitiveProvider()
        router = MediaProviderRouterV2([provider])
        candidates = router.search(
            "very long overly specific maritime documentary visual query",
            ["ship"],
            [],
        )
        self.assertEqual([c["id"] for c in candidates], ["fallback-1"])
        self.assertGreaterEqual(len(provider.queries), 2)
        self.assertEqual(provider.queries[0], "very long overly specific maritime documentary visual query")

    def test_router_query_fallback_does_not_relax_avoid_filter(self):
        class Provider:
            name = "test"
            def search(self, query, must, avoid, **kwargs):
                return [{
                    "fonte": "test",
                    "tipo": "image",
                    "id": "bad",
                    "url": "https://example.invalid/bad.jpg",
                    "descricao": "ship radio",
                    "must_hits": 1,
                    "avoid_hits": 1,
                    "score": 90,
                }]
        router = MediaProviderRouterV2([Provider()])
        self.assertEqual(router.search("very long query", ["ship"], ["radio"]), [])

    def test_router_falls_back_per_asset(self):
        a={"fonte":"pexels","tipo":"video","id":"a","url":"https://invalid/a.mp4","must_hits":1,"avoid_hits":0,"score":90}
        b={"fonte":"pixabay","tipo":"video","id":"b","url":"https://invalid/b.mp4","must_hits":1,"avoid_hits":0,"score":80}
        router=MediaProviderRouterV2([FakeProvider("pexels",[a]),FakeProvider("pixabay",[b])])
        self.assertEqual([x["id"] for x in router.search("x",["x"],[])],["a","b"])

    def test_router_rejects_path_traversal_short_id(self):
        class DownloadProvider:
            name = "test"
            def search(self, query, must, avoid):
                return []
        router = MediaProviderRouterV2([DownloadProvider()])
        with patch("media_provider_router_v2.requests.get") as get:
            ok, path, meta = router.download(
                {"fonte": "test", "tipo": "video", "id": "x", "url": "https://example.invalid/x.mp4"},
                1,
                "../ESCAPE",
            )
        self.assertFalse(ok)
        self.assertEqual(meta["error_class"], "SHORT_ID_INVALID")
        get.assert_not_called()

    def test_router_rejects_invalid_scene_number(self):
        router = MediaProviderRouterV2([])
        ok, path, meta = router.download(
            {"fonte": "test", "tipo": "video", "id": "x", "url": "https://example.invalid/x.mp4"},
            0,
            "SAFE_SHORT",
        )
        self.assertFalse(ok)
        self.assertEqual(meta["error_class"], "SCENE_NUMBER_INVALID")

    def test_engine_retries_next_candidate_after_download_failure(self):
        class FakeEngineProvider:
            def __init__(self):
                self.calls = []
            def search(self, *args, **kwargs):
                return [
                    {
                        "fonte": "pexels", "id": "a", "tipo": "video",
                        "must_hits": 1, "avoid_hits": 0, "descricao": "test media candidate",
                    },
                    {
                        "fonte": "pixabay", "id": "b", "tipo": "video",
                        "must_hits": 1, "avoid_hits": 0, "descricao": "test media candidate",
                    },
                ]
            def prepare(self, candidates, total_must):
                return candidates
            def download(self, candidate, scene_number, short_id):
                self.calls.append(candidate["id"])
                if candidate["id"] == "a":
                    return False, "", {"error_class": "DOWNLOAD_FAILED"}
                return True, "/tmp/verified-b.mp4", {"validated": True}
        fake = FakeEngineProvider()
        with patch.object(media_engine_v2, "PROVIDER", fake), \
             patch.object(media_engine_v2, "validate_asset", return_value={"probe": {"width": 1920, "height": 1080}, "sha256": "b"}), \
             patch.object(media_engine_v2, "_candidate_record", return_value={"asset_id": "b"}), \
             patch.object(media_engine_v2, "_verify_scene_pixels", return_value={"status": "PASS"}):
            result = media_engine_v2.acquire_scene(
                "SID_B", 1, {"query": "test", "must_have": ["test"], "avoid": []}, Path("/tmp")
            )
        self.assertEqual(fake.calls, ["a", "b"])
        self.assertEqual(result["asset_id"], "b")

    def test_resume_existing_asset_does_not_query_provider(self):
        with tempfile.TemporaryDirectory() as td:
            media_dir = Path(td)
            asset = media_dir / "scene_01.jpg"
            sidecar = media_dir / "scene_01.json"
            asset.write_bytes(b"x" * 2000)
            digest = media_engine_v2.sha256(asset)
            write_cached_asset_sidecar(
                sidecar,
                asset,
                {"must_have": ["test"]},
                media_dir.name.removeprefix("short_"),
                1,
            )
            with patch.object(media_engine_v2, "ffprobe_asset", return_value={"width": 1080, "height": 1920}), \
                 patch.object(media_engine_v2, "validate_asset", return_value={"sha256": digest, "probe": {"width": 1080, "height": 1920}, "validated": True}):
                record = media_engine_v2._existing_asset_record(
                    media_dir, 1, {"must_have": ["test"]}
                )
            self.assertIsNotNone(record)
            self.assertEqual(record["checksum_sha256"], digest)

    def test_validator_rejects_html_jpg(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"bad.jpg"
            p.write_bytes(b"<html>" + b"x"*2000)
            with self.assertRaises(ValueError):
                validate(p)

    def test_validator_rejects_empty_media(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"bad.mp4"; p.write_bytes(b"")
            with self.assertRaises(ValueError):
                validate(p)

    def test_provider_module_does_not_import_legacy(self):
        import media_provider_v2
        self.assertNotIn("midia", getattr(media_provider_v2,"__dict__",{}))

    def test_short_ids_are_isolated_by_router_output_path(self):
        router = MediaProviderRouterV2([])
        with patch("media_provider_router_v2.requests.get") as get:
            get.side_effect = AssertionError("network must not be reached for invalid IDs")
            for sid in ("../OTHER", "short/../OTHER", "A B"):
                ok, _, meta = router.download(
                    {"fonte": "test", "tipo": "video", "id": "x", "url": "https://example.invalid/x.mp4"},
                    1, sid,
                )
                self.assertFalse(ok)
                self.assertEqual(meta["error_class"], "SHORT_ID_INVALID")

    def test_existing_asset_is_scoped_to_media_directory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_a = root / "short_A"
            media_b = root / "short_B"
            media_a.mkdir(); media_b.mkdir()
            asset = media_a / "scene_01.jpg"
            asset.write_bytes(b"x" * 2000)
            digest = media_engine_v2.sha256(asset)
            write_cached_asset_sidecar(
                media_a / "scene_01.json",
                asset,
                {"must_have": ["x"]},
                media_a.name.removeprefix("short_"),
                1,
            )
            with patch.object(media_engine_v2, "ffprobe_asset", return_value={"width": 1080, "height": 1920}), \
                 patch.object(media_engine_v2, "validate_asset", return_value={"sha256": digest, "probe": {"width": 1080, "height": 1920}, "validated": True}):
                self.assertIsNotNone(media_engine_v2._existing_asset_record(media_a, 1, {"must_have": ["x"]}))
                self.assertIsNone(media_engine_v2._existing_asset_record(media_b, 1, {"must_have": ["x"]}))

    def test_validator_rejects_fake_tiny_or_uniform_jpeg_signature(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "fake.jpg"
            p.write_bytes(b"\xff\xd8\xff" + b"\x00" * 3000)
            with patch("media_validator_v2.probe", side_effect=ValueError("PROBE_FAIL")):
                with self.assertRaises(ValueError):
                    validate(p)

    def test_validator_rejects_invalid_visual_dimensions(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.jpg"
            p.write_bytes(b"\xff\xd8\xff" + b"x" * 3000)
            with patch("media_validator_v2.probe", side_effect=ValueError("INVALID_DIMENSIONS")):
                with self.assertRaisesRegex(ValueError, "INVALID_DIMENSIONS"):
                    validate(p)

    def test_build_manifest_reuses_verified_asset_without_provider(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media_engine_v2.BASE = base
            sid = "SHORT_A"
            (base / "roteiros").mkdir()
            (base / "imagens" / f"short_{sid}").mkdir(parents=True)
            (base / "roteiros" / f"scene_map_{sid}.json").write_text(
                __import__("json").dumps({"scenes": [{"query": "test", "must_have": ["test"]}]}),
                encoding="utf-8",
            )
            asset = base / "imagens" / f"short_{sid}" / "scene_01.jpg"
            asset.write_bytes(b"x" * 2000)
            digest = media_engine_v2.sha256(asset)
            write_cached_asset_sidecar(
                asset.parent / "scene_01.json",
                asset,
                {"query": "test", "must_have": ["test"]},
                sid,
                1,
            )
            with patch.object(media_engine_v2, "ffprobe_asset", return_value={"width": 1080, "height": 1920}), \
                 patch.object(media_engine_v2, "validate_asset", return_value={"sha256": digest, "probe": {"width": 1080, "height": 1920}, "validated": True}), \
                 patch.object(media_engine_v2.PROVIDER, "search", side_effect=AssertionError("resume must not query")):
                manifest = media_engine_v2.build_manifest(sid)
            self.assertEqual(manifest["short_id"], sid)
            self.assertEqual(manifest["scene_count"], 1)
            self.assertTrue((base / "manifests" / f"media_{sid}.json").is_file())

    def test_manifest_matches_render_engine_v2_contract(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media_engine_v2.BASE = base
            sid = "SHORT_CONTRACT"
            (base / "roteiros").mkdir()
            (base / "imagens" / f"short_{sid}").mkdir(parents=True)
            (base / "roteiros" / f"scene_map_{sid}.json").write_text(
                __import__("json").dumps({"scenes": [{"scene_id": "s1", "query": "test", "must_have": []}]}),
                encoding="utf-8",
            )
            asset = base / "imagens" / f"short_{sid}" / "scene_01.jpg"
            asset.write_bytes(b"x" * 2000)
            digest = media_engine_v2.sha256(asset)
            (asset.parent / "scene_01.json").write_text(
                __import__("json").dumps({"checksum_sha256": digest, "query_relevance": {"ok": True, "matched_terms": ["test"], "matched_count": 1, "query_term_count": 1, "required_terms": 1, "ratio": 1.0}, "must_total": 0, "validated": True, "short_id": sid, "scene_number": 1}),
                encoding="utf-8",
            )
            candidate = {
                "fonte": "Mock",
                "id": "manifest-asset",
                "tipo": "imagem",
                "url": "https://example.test/manifest.jpg",
                "descricao": "test image",
                "must_hits": 0,
                "avoid_hits": 0,
                "score": 10,
                "query_relevance": {
                    "ok": True,
                    "matched_terms": ["test"],
                    "matched_count": 1,
                    "query_term_count": 1,
                },
            }
            with patch.object(media_engine_v2, "ffprobe_asset", return_value={"width": 1080, "height": 1920}), \
                 patch.object(media_engine_v2, "validate_asset", return_value={"sha256": digest, "probe": {"width": 1080, "height": 1920}, "validated": True}), \
                 patch.object(media_engine_v2.PROVIDER, "search", return_value=[candidate]), \
                 patch.object(media_engine_v2.PROVIDER, "prepare", return_value=[candidate]), \
                 patch.object(media_engine_v2.PROVIDER, "download", return_value=(True, str(asset), {})), \
                 patch.object(media_engine_v2, "_verify_scene_pixels", return_value={"status": "PASS", "must": [], "avoid": []}):
                manifest = media_engine_v2.build_manifest(sid)
            self.assertEqual(manifest["schema_version"], "media-manifest-v2")
            self.assertEqual(manifest["short_id"], sid)
            self.assertEqual(len(manifest["scenes"]), 1)
            self.assertIsInstance(manifest["scenes"][0]["asset"], dict)
            self.assertTrue(manifest["scenes"][0]["asset"]["validated"])
            self.assertTrue((base / "manifests" / f"media_{sid}.json").is_file())

    def test_render_manifest_rejects_cross_short_asset(self):
        source = __import__("render_engine_v2")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sid = "SHORT_A"
            other = base / "imagens" / "short_SHORT_B"
            other.mkdir(parents=True)
            asset = other / "scene_01.jpg"
            asset.write_bytes(b"x" * 2000)
            manifest = {
                "schema_version": "media-manifest-v2", "short_id": sid,
                "scene_count": 1, "scenes": [{"asset": {"validated": True, "path": str(asset)}}],
            }
            (base / "roteiros").mkdir()
            (base / "audios").mkdir()
            (base / "videos").mkdir()
            (base / "manifests").mkdir()
            (base / "roteiros" / ("scene_map_" + sid + ".json")).write_text(__import__("json").dumps({"scenes":[{}]}), encoding="utf-8")
            (base / "roteiros" / ("pro_edit_plan_" + sid + ".json")).write_text(__import__("json").dumps({"scenes":[{}]}), encoding="utf-8")
            (base / "manifests" / ("media_" + sid + ".json")).write_text(__import__("json").dumps(manifest), encoding="utf-8")
            (base / "audios" / ("short_" + sid + ".mp3")).write_bytes(b"x")
            source.BASE = base
            with patch.object(source, "audio_duration", return_value=1.0):
                with self.assertRaisesRegex(RuntimeError, "media_manifest_asset_scope"):
                    source.build_job(sid)


    def test_render_validate_input_rejects_cross_short_job_scope(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            job = base / "render_jobs" / "SHORT_A" / "render_001"
            job.mkdir(parents=True)
            (base / "imagens" / "short_SHORT_A").mkdir(parents=True)
            (job / "job.json").write_text('{"short_id":"SHORT_B","render_id":"render_001"}', encoding="utf-8")
            (job / "manifest.json").write_text('{"short_id":"SHORT_B","assets":[]}', encoding="utf-8")
            (job / "timeline.json").write_text('{"short_id":"SHORT_B","scenes":[]}', encoding="utf-8")
            with patch.object(render_engine_v2, "BASE", base):
                with self.assertRaisesRegex(RuntimeError, "job_scope"):
                    render_engine_v2.validate_input(job)

    def test_render_main_revalidates_existing_passed_lineage(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sid = "SHORT_PASS_REVALIDATE"
            job = base / "render_jobs" / sid / "render_001"
            job.mkdir(parents=True)
            (job / "state.json").write_text(
                __import__("json").dumps({"status": "PASSED"}), encoding="utf-8"
            )
            (job / "render_report.json").write_text(
                __import__("json").dumps({"status": "PASSED", "short_id": sid}), encoding="utf-8"
            )
            (job / "job.json").write_text(
                __import__("json").dumps({"short_id": sid, "render_id": "render_001", "duration_target": 1}),
                encoding="utf-8",
            )
            (job / "manifest.json").write_text(
                __import__("json").dumps({"short_id": sid, "assets": []}), encoding="utf-8"
            )
            (job / "timeline.json").write_text(
                __import__("json").dumps({"short_id": sid, "scenes": []}), encoding="utf-8"
            )
            (base / "roteiros").mkdir()
            (base / "audios").mkdir()
            (base / "videos").mkdir()
            (base / "manifests").mkdir()
            (base / "roteiros" / ("scene_map_" + sid + ".json")).write_text(
                __import__("json").dumps({"scenes": []}), encoding="utf-8"
            )
            (base / "roteiros" / ("pro_edit_plan_" + sid + ".json")).write_text(
                __import__("json").dumps({"scenes": []}), encoding="utf-8"
            )
            (base / "audios" / ("short_" + sid + ".mp3")).write_bytes(b"x")
            (base / "videos" / ("short_" + sid + ".ass")).write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,80,1\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\nDialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Test\n", encoding="utf-8")
            (base / "videos" / ("short_v6_" + sid + ".mp4")).write_bytes(b"x" * 2000)
            media = base / "imagens" / ("short_" + sid)
            media.mkdir(parents=True)
            media_asset = media / "scene_01.jpg"
            media_manifest = {"schema_version": "media-manifest-v2", "short_id": sid, "immutable": True,
                              "scene_count": 1, "scenes": [{"scene_id": "1", "scene_number": 1,
                              "asset": {"validated": True, "path": str(media_asset)}}]}
            (base / "manifests" / ("media_" + sid + ".json")).write_text(__import__("json").dumps(media_manifest), encoding="utf-8")
            (base / "roteiros" / ("scene_map_" + sid + ".json")).write_text(__import__("json").dumps({"scenes": [{"scene": 1, "segment": "test", "words": 1}]}), encoding="utf-8")
            (base / "roteiros" / ("pro_edit_plan_" + sid + ".json")).write_text(__import__("json").dumps({"scenes": [{"scene": 1, "pace_multiplier": 1.0}]}), encoding="utf-8")
            with patch.object(render_engine_v2, "BASE", base):
                with patch.object(render_engine_v2, "audio_duration", return_value=1.0):
                    with patch.object(
                        render_engine_v2, "validate_output",
                        side_effect=RuntimeError("QUALITY_GATE_FAIL:stale_output"),
                    ) as validate:
                        with patch.object(
                            render_engine_v2.sys, "argv",
                            ["render_engine_v2.py", "--short-id", sid],
                        ):
                            self.assertNotEqual(render_engine_v2.main(), 0)
                        validate.assert_called_once()

    def test_render_main_does_not_trust_stale_passed_state(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sid = "SHORT_PASS"
            job = base / "render_jobs" / sid / "render_001"
            job.mkdir(parents=True)
            (job / "state.json").write_text('{"status":"PASSED"}', encoding="utf-8")
            (job / "render_report.json").write_text('{"status":"PASSED","short_id":"SHORT_PASS"}', encoding="utf-8")
            (job / "job.json").write_text('{"short_id":"SHORT_PASS","render_id":"render_001","duration_target":1}', encoding="utf-8")
            (job / "manifest.json").write_text('{"short_id":"SHORT_PASS","assets":[]}', encoding="utf-8")
            (job / "timeline.json").write_text('{"short_id":"SHORT_PASS","scenes":[]}', encoding="utf-8")
            (base / "roteiros").mkdir()
            (base / "audios").mkdir()
            (base / "manifests").mkdir()
            (base / "imagens" / ("short_" + sid)).mkdir(parents=True)
            (base / "roteiros" / ("scene_map_" + sid + ".json")).write_text('{"scenes":[{"scene":1,"segment":"test","words":1}]}', encoding="utf-8")
            (base / "roteiros" / ("pro_edit_plan_" + sid + ".json")).write_text('{"scenes":[{"scene":1,"pace_multiplier":1.0}]}', encoding="utf-8")
            (base / "audios" / ("short_" + sid + ".mp3")).write_bytes(b"x")
            (base / "videos").mkdir()
            (base / "videos" / ("short_" + sid + ".ass")).write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,80,1\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\nDialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Test\n", encoding="utf-8")
            asset = base / "imagens" / ("short_" + sid) / "scene_01.jpg"
            media_manifest = {"schema_version":"media-manifest-v2","short_id":sid,"immutable":True,"scene_count":1,
                              "scenes":[{"scene_id":"1","scene_number":1,"asset":{"validated":True,"path":str(asset)}}]}
            (base / "manifests" / ("media_" + sid + ".json")).write_text(__import__("json").dumps(media_manifest), encoding="utf-8")
            with patch.object(render_engine_v2, "BASE", base):
                with patch.object(render_engine_v2, "audio_duration", return_value=1.0):
                    with patch.object(render_engine_v2.sys, "argv", ["render_engine_v2.py", "--short-id", sid]):
                        self.assertNotEqual(render_engine_v2.main(), 0)

    def test_scene_verification_intent_preserves_editorial_context(self):
        intent = media_engine_v2._scene_verification_intent(
            "O caso aconteceu nos montes Urais.",
            "remote snowy mountain slope",
            {
                "main_subject": "Kholat Syakhl mountain slope",
                "environment": "winter mountain terrain",
                "location": "Kholat Syakhl",
                "era": "1959",
            },
            "O Caso Dyatlov",
        )
        for expected in (
            "Topic: O Caso Dyatlov",
            "Narration: O caso aconteceu nos montes Urais.",
            "Main subject: Kholat Syakhl mountain slope",
            "Environment: winter mountain terrain",
            "Location: Kholat Syakhl",
            "Historical period: 1959",
            "Visual direction: remote snowy mountain slope",
        ):
            self.assertIn(expected, intent)

    def test_scene_context_gate_blocks_explicit_foreign_location(self):
        scene = {"location": "Kholat Syakhl", "era": "1959"}
        candidate = {
            "title": "Juneau Icefield and Taku Glacier",
            "description": "Aerial photograph of Alaska, United States.",
        }
        result = media_engine_v2._candidate_context_conflict(
            scene, candidate, "O Caso Dyatlov"
        )
        self.assertIn("geographic_context_conflict", result)

    def test_scene_context_gate_blocks_explicit_wrong_historical_period(self):
        scene = {
            "location": "Soviet Union",
            "era": "1959",
            "visual_mode": "document",
            "main_subject": "archival document",
        }
        candidate = {
            "title": "Soviet decree dated 8 February 1970",
            "description": "Government decree dated 8 February 1970, Soviet archival document.",
        }
        result = media_engine_v2._candidate_context_conflict(
            scene, candidate, "O Caso Dyatlov"
        )
        self.assertIn("historical_period_conflict", result)

    def test_scene_context_gate_uses_topic_location_when_director_omits_it(self):
        scene = {"location": "", "era": "1950s", "main_subject": "archival case files"}
        candidate = {
            "title": "National Archives and Records Administration photograph",
            "description": "Two children in a United States archival photograph.",
        }
        result = media_engine_v2._candidate_context_conflict(
            scene, candidate, "O Caso Dyatlov"
        )
        self.assertIn("geographic_context_conflict", result)

    def test_scene_context_gate_does_not_reject_missing_geography_or_date_metadata(self):
        scene = {"location": "Kholat Syakhl", "era": "1959"}
        candidate = {
            "title": "Snowy mountain landscape",
            "description": "Snow-covered mountain slope.",
        }
        self.assertIsNone(
            media_engine_v2._candidate_context_conflict(
                scene, candidate, "O Caso Dyatlov"
            )
        )


    def test_historical_aviator_scene_intent_uses_observable_composition(self):
        intent = media_engine_v2._visual_scene_intent(
            "early female aviator standing outdoors",
            ["person"],
        )
        self.assertEqual(intent, "person standing outdoors")

    def test_aviator_scene_keeps_person_must_and_modern_airport_avoid(self):
        from unittest.mock import patch
        from pathlib import Path

        expected = {"status": "PASS"}
        with patch(
            "media_visual_verifier.verify_image_requirements",
            return_value=expected,
        ) as verify:
            result = media_engine_v2._verify_scene_pixels(
                Path("unused-scene.jpg"),
                ["person"],
                ["modern airport"],
                "early female aviator standing outdoors",
                {"tipo": "imagem"},
            )

        self.assertEqual(result, expected)
        verify.assert_called_once_with(
            Path("unused-scene.jpg"),
            ["person"],
            ["modern airport"],
            scene_intent="person standing outdoors",
        )

    def test_non_aviation_human_scene_intent_is_not_rewritten(self):
        intent = media_engine_v2._visual_scene_intent(
            "person standing beside a red bicycle outdoors",
            ["person"],
        )
        self.assertEqual(intent, "person standing beside a red bicycle outdoors")

    def test_scene_context_gate_allows_current_location_broll_for_historical_setting(self):
        scene = {
            "location": "Ural mountains",
            "era": "1959",
            "visual_mode": "location",
            "main_subject": "snowy mountain slope",
        }
        candidate = {
            "title": "Ural mountain winter landscape",
            "description": "Photograph of a snowy Ural mountain slope taken in 2021.",
        }
        self.assertIsNone(
            media_engine_v2._candidate_context_conflict(
                scene, candidate, "O Caso Dyatlov"
            )
        )

    def test_live_mary_celeste_hero_scene_targets_named_historical_engraving(self):
        scene = {
            "query": "abandoned sailing ship drifting on ocean",
            "segment": (
                "Provisões intocadas, velas içadas e zero tripulantes: "
                "o bizarro mistério do navio encontrado à deriva."
            ),
            "visual_mode": "location",
            "must_have": ["ship"],
            "avoid": ["modern boat"],
        }
        result = media_engine_v2._normalize_mary_celeste_abandoned_ship_visual_query(
            scene, "O mistério do navio Mary Celeste"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Mary Celeste engraving")
        self.assertEqual(scene["must_have"], ["ship", "Mary Celeste"])
        self.assertEqual(scene["main_subject"], "Mary Celeste brigantine (historical engraving)")

    def test_mary_celeste_topic_does_not_turn_atlantic_map_into_ship_image(self):
        scene = {
            "query": "vintage nautical map of the atlantic ocean high contrast map",
            "segment": (
                "Em quatro de dezembro de mil oitocentos e setenta e dois, "
                "um navio foi encontrado no Oceano Atlântico."
            ),
            "visual_mode": "map_context",
            "must_have": ["ocean"],
        }
        result = media_engine_v2._normalize_mary_celeste_abandoned_ship_visual_query(
            scene, "O mistério do navio Mary Celeste"
        )
        self.assertIsNone(result)
        self.assertEqual(
            scene["query"],
            "vintage nautical map of the atlantic ocean high contrast map",
        )
        self.assertEqual(scene["must_have"], ["ocean"])

    def test_mary_celeste_two_ship_scene_keeps_both_vessels_in_visual_query(self):
        scene = {
            "query": "two vintage sailing ships meeting at sea",
            "segment": "O Mary Celeste foi encontrado pelo bergantim Dei Gratia.",
            "visual_mode": "location",
            "must_have": ["ship"],
        }
        result = media_engine_v2._normalize_mary_celeste_abandoned_ship_visual_query(
            scene, "O mistério do navio Mary Celeste"
        )
        self.assertIsNone(result)
        self.assertEqual(scene["query"], "two vintage sailing ships meeting at sea")

if __name__ == "__main__":
    unittest.main()
