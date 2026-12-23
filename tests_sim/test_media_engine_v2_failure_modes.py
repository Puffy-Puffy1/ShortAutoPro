import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import media_engine_v2
import media_must_verifier

class MediaEngineV2FailureTests(unittest.TestCase):

    def test_narrated_historical_event_date_uses_archival_document_contract(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            scene_map = {
                "scenes": [{
                    "scene": 2,
                    "segment": "aeronave O evento ocorreu em 21 de outubro de 1978",
                    "query": "vintage calendar page october 1978 date",
                    "must_have": ["date calendar"],
                    "avoid": ["digital clock", "modern interface"],
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(scenes[0]["query"], "archival aviation report october 1978")
        self.assertEqual(scenes[0]["must_have"], ["document"])
        self.assertIn("modern interface", scenes[0]["avoid"])
        self.assertIn(
            "period-appropriate archival paper records",
            scenes[0]["preferred_visuals"],
        )

    def test_date_only_intro_uses_adjacent_scene_context_instead_of_calendar(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            scene_map = {
                "scenes": [
                    {
                        "scene": 1,
                        "segment": "Em 1872,",
                        "query": "vintage 19th century calendar date display",
                        "must_have": ["calendar"],
                        "avoid": ["modern clock", "digital watch"],
                    },
                    {
                        "scene": 2,
                        "segment": "este navio foi achado navegando perfeitamente, mas totalmente vazio.",
                        "query": "abandoned sailing ship at sea",
                        "must_have": ["ship"],
                        "avoid": ["crowded deck", "modern boat"],
                    },
                ]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(
            scenes[0]["query"],
            "abandoned sailing ship at sea historical context 1872",
        )
        self.assertEqual(scenes[0]["must_have"], ["ship"])
        self.assertEqual(scenes[0]["era"], "1872")
        self.assertNotIn("modern clock", scenes[0]["avoid"])
        self.assertNotIn("digital watch", scenes[0]["avoid"])
        self.assertEqual(scenes[1]["query"], "abandoned sailing ship at sea")

    def test_strasbourg_dancing_plague_group_scene_uses_retrospective_lithograph(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "A dança de São Vito de 1518", encoding="utf-8"
            )
            scene_map = {
                "scenes": [{
                    "scene": 4,
                    "segment": "quando entre 50 e 400 pessoas começaram a dançar ao longo de semanas.",
                    "query": "crowd of people in medieval clothing dancing in narrow street",
                    "must_have": ["crowd"],
                    "avoid": ["stage", "music instruments", "cartoon", "digital art"],
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(
            scenes[0]["query"],
            "Danse Saint Guy 1518 Charles Spindler 1893 lithograph",
        )
        self.assertEqual(scenes[0]["must_have"], ["crowd"])
        self.assertEqual(scenes[0]["visual_mode"], "human_context")
        self.assertIn("1893", scenes[0]["era"])
        self.assertIn("retrospective 1893 lithograph", scenes[0]["visual_evidence_note"].lower())
        self.assertNotIn("stage", scenes[0]["avoid"])
        self.assertNotIn("music instruments", scenes[0]["avoid"])
        self.assertIn("cartoon", scenes[0]["avoid"])
        self.assertEqual(scenes[0]["alt_queries"][0], "Danse Saint Guy 1518 Charles Spindler lithograph")

    def test_unrelated_multiweek_crowd_scene_does_not_use_dancing_plague_artwork(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "History of medieval markets", encoding="utf-8"
            )
            scene_map = {
                "scenes": [{
                    "scene": 4,
                    "segment": "A large crowd gathered for weeks in the market square.",
                    "query": "crowd in medieval market square",
                    "must_have": ["crowd"],
                    "avoid": ["modern"],
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(scenes[0]["query"], "crowd in medieval market square")
        self.assertNotIn("visual_evidence_note", scenes[0])

    def test_explicit_calendar_narration_keeps_calendar_must(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            scene_map = {
                "scenes": [{
                    "scene": 2,
                    "segment": "O investigador consultou o calendário de outubro de 1978",
                    "query": "vintage calendar page october 1978 date",
                    "must_have": ["date calendar"],
                    "avoid": ["digital clock"],
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(scenes[0]["query"], "vintage calendar page october 1978 date")
        self.assertEqual(scenes[0]["must_have"], ["date calendar"])

    def test_dyatlov_official_finding_uses_original_public_domain_closing_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "Incidente do Passo Dyatlov", encoding="utf-8"
            )
            scene_map = {
                "scenes": [{
                    "scene": 5,
                    "segment": "Autoridades da época determinaram que uma força desconhecida provocara as mortes.",
                    "query": "old soviet era investigation file with stamps and text",
                    "must_have": ["document"],
                    "avoid": ["smartphone", "laptop"],
                    "visual_mode": "document",
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        scene = scenes[0]
        self.assertEqual(scene["query"], "Dyatlov.Volume 1.Page 387")
        self.assertEqual(scene["must_have"], ["document"])
        self.assertEqual(scene["visual_mode"], "document")
        self.assertEqual(scene["era"], "28 May 1959")
        self.assertEqual(scene["main_subject"], "page 4 of the official 1959 Dyatlov Pass case-closing resolution")
        self.assertIn("not independent proof", scene["visual_evidence_note"])
        self.assertIn("Dyatlov Pass 1959 resolution to close criminal case page 387", scene["alt_queries"])

    def test_dyatlov_closing_resolution_normalization_is_scoped(self):
        scene = {
            "segment": "Autoridades determinaram que uma força desconhecida causou as mortes.",
            "query": "old soviet case file",
            "must_have": ["document"],
            "visual_mode": "document",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_closing_resolution_scene(
                scene, "história de outro caso"
            )
        )
        unrelated = {
            "segment": "Autoridades divulgaram uma nota sobre o clima.",
            "query": "old soviet case file",
            "must_have": ["document"],
            "visual_mode": "document",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_closing_resolution_scene(
                unrelated, "Incidente do Passo Dyatlov"
            )
        )

    def test_dyatlov_opening_hook_uses_attributed_january_1958_archival_photo(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "Incidente do Passo Dyatlov", encoding="utf-8"
            )
            scene_map = {
                "scenes": [{
                    "scene": 1,
                    "segment": "Por que nove esquiadores experientes",
                    "query": "group of soviet skiers wearing winter gear",
                    "must_have": ["skiers"],
                    "avoid": ["summer", "beach"],
                    "visual_mode": "human_context",
                    "shot_type": "medium",
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        scene = scenes[0]
        self.assertEqual(scene["query"], "51906843848")
        self.assertEqual(scene["must_have"], ["ski equipment", "tent"])
        self.assertEqual(scene["era"], "January 1958")
        self.assertEqual(scene["location"], "Subpolar Urals, Soviet Union")
        self.assertIn("not a group portrait of all nine", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("51906843848", scene["alt_queries"][0])

        evidence = media_must_verifier.verified_must(
            {
                "title": "Поход на Приполярный Урал (январь 1958 года) - 51906843848.jpg",
                "description": "Установка палатки на лыжи",
            },
            {"must_have": ["ski equipment", "tent"]},
        )
        self.assertEqual(evidence["hits"], 2)
        self.assertEqual(evidence["missing"], [])

    def test_dyatlov_opening_hook_normalization_is_scoped(self):
        scene = {
            "segment": "Por que nove esquiadores experientes",
            "query": "group of soviet skiers wearing winter gear",
            "must_have": ["skiers"],
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_opening_ski_scene(
                scene, "história de outro incidente histórico"
            )
        )
        unrelated_scene = {
            "segment": "Nove esquiadores montaram uma barraca durante a expedição.",
            "query": "skiers setting up a tent in winter",
            "must_have": ["skiers"],
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_opening_ski_scene(
                unrelated_scene, "Incidente do Passo Dyatlov"
            )
        )

    def test_dyatlov_snow_scene_uses_historical_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "snow",
            ["snow"],
            avoid=["hospital interior", "blood"],
            scene_context="1959 Dyatlov Pass winter expedition",
        )
        self.assertEqual(
            queries,
            [
                "1959 Dyatlov Pass archival winter expedition campsite snow",
                "historical Soviet hikers snowy Ural mountain slope 1959",
                "Dyatlov Pass winter wilderness archival photograph",
            ],
        )

    def test_coded_letter_uses_topic_specific_archival_queries(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "O caso do assassino do Zodíaco", encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                topic = media_engine_v2._topic_context_for_scene("X")
                queries = media_engine_v2._targeted_visual_search_queries(
                    "vintage coded letter police puzzle",
                    ["document"],
                    avoid=["modern smartphone"],
                    scene_context=(
                        "Um assassino em série enviou cartas cifradas " + topic
                    ),
                )

        self.assertEqual(
            queries[:2],
            [
                "Zodiac Killer archival handwritten cipher letter",
                "1969 Zodiac Killer coded letter on paper",
            ],
        )

    def test_critical_low_resolution_candidate_is_rejected_and_next_candidate_used(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_01.jpg"
            candidate_low = {
                "fonte": "Mock", "id": "low", "tipo": "imagem", "must_hits": 1,
                "descricao": "ship at sea",
            }
            candidate_good = {
                "fonte": "Mock", "id": "good", "tipo": "imagem", "must_hits": 1,
                "descricao": "ship at sea",
            }
            def download(candidate, number, sid):
                destination.write_bytes(b"asset-bytes-" + candidate["id"].encode())
                return True, str(destination), {}
            def validate(path):
                is_low = b"low" in Path(path).read_bytes()
                return {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 100, "height": 100} if is_low else {"width": 1920, "height": 1080},
                }
            with patch.object(media_engine_v2.PROVIDER, "search", return_value=[candidate_low, candidate_good]), \
                 patch.object(media_engine_v2.PROVIDER, "prepare", return_value=[candidate_low, candidate_good]), \
                 patch.object(media_engine_v2.PROVIDER, "download", side_effect=download), \
                 patch.object(media_engine_v2, "validate_asset", side_effect=validate), \
                 patch("media_visual_verifier.verify_image_requirements", return_value={"status": "PASS"}), \
                 patch.object(media_engine_v2, "_local_library_asset", return_value=None):
                result = media_engine_v2.acquire_scene(
                    "X", 1, {"query": "ship", "must_have": ["ship"]}, media
                )
            self.assertEqual(result["asset_id"], "good")
            self.assertEqual(result["probe"]["width"], 1920)

    def test_minimum_visual_resolution_requires_720p_equivalent_source(self):
        self.assertIsNotNone(media_engine_v2._resolution_issue({"width": 100, "height": 100}))
        self.assertIsNotNone(media_engine_v2._resolution_issue({"width": 640, "height": 360}))
        self.assertIsNone(media_engine_v2._resolution_issue({"width": 1280, "height": 720}))
        self.assertIsNone(media_engine_v2._resolution_issue({"width": 720, "height": 1280}))
        self.assertIsNotNone(media_engine_v2._resolution_issue({"width": 0, "height": 0}))

    def test_empty_provider_is_media_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td); media=base/"imagens"/"short_X"; media.mkdir(parents=True)
            with patch.object(media_engine_v2.PROVIDER, "search", return_value=[]), patch.object(media_engine_v2, "_local_library_asset", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE"):
                    media_engine_v2.acquire_scene("X", 1, {"query":"ship","must_have":["ship"]}, media)

    def test_download_failure_is_not_success(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td); media=base/"imagens"/"short_X"; media.mkdir(parents=True)
            candidate={"fonte":"Mock","id":"1","tipo":"imagem","must_hits":1,"descricao":"ship on the ocean"}
            with patch.object(media_engine_v2.PROVIDER, "search", return_value=[candidate]),                  patch.object(media_engine_v2.PROVIDER, "prepare", return_value=[candidate]),                  patch.object(media_engine_v2.PROVIDER, "download", return_value=(False, str(media/"scene_01.jpg"), {"error_class":"DOWNLOAD_FAILED"})),                  patch.object(media_engine_v2, "_local_library_asset", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_DOWNLOAD_FAILED"):
                    media_engine_v2.acquire_scene("X",1,{"query":"ship","must_have":["ship"]},media)

    def test_local_library_is_only_fallback_after_provider_failure(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media = base/"imagens"/"short_X"
            media.mkdir(parents=True)
            asset = media/"scene_01.jpg"
            asset.write_bytes(b"valid-local-asset")
            with patch.object(media_engine_v2.PROVIDER, "search", return_value=[]), \
                 patch.object(media_engine_v2, "_local_library_asset", return_value={
                     "source":"LocalLibrary","asset_id":"sha256:test",
                     "path":str(asset),"checksum_sha256":"expected","validated":True
                 }) as local:
                result = media_engine_v2.acquire_scene(
                    "X", 1, {"query":"ship","must_have":["ship"]}, media
                )
                local.assert_called_once()
                self.assertEqual(result["source"], "LocalLibrary")

    def test_relaxed_verified_candidate_keeps_must_hits_in_manifest_record(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_01.jpg"
            destination.write_bytes(b"mock image bytes")
            candidate = {
                "fonte": "Mock", "id": "verified-1", "tipo": "imagem",
                "must_hits": 0, "avoid_hits": 0, "score": 80,
                "descricao": "ship on the ocean",
            }
            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[candidate], [candidate], [], [], []]
            ) as search, patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 1, "missing": []},
            ), patch.object(
                media_engine_v2.PROVIDER,
                "download",
                return_value=(True, str(destination), {}),
            ), patch.object(
                media_engine_v2, "validate_asset",
                return_value={"sha256": media_engine_v2.sha256(destination), "probe": {"width": 1920, "height": 1080}},
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements",
                return_value={"status": "PASS", "must": [], "avoid": []},
            ):
                result = media_engine_v2.acquire_scene(
                    "X", 1, {"query": "long query", "must_have": ["ship"]}, media
                )
            self.assertEqual(search.call_args_list[1].args[0], "long query ship")
            self.assertEqual(result["must_hits"], 1)
            self.assertEqual(result["must_total"], 1)
            self.assertEqual(result["verification_mode"], "gemini_visual_must")

    def test_relaxed_query_does_not_accept_irrelevant_asset_even_if_must_matches(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_01_wikimedia.jpg"
            candidate = {
                "fonte": "Wikimedia", "id": "generic-money-image", "tipo": "imagem",
                "must_hits": 1, "avoid_hits": 0, "score": 100,
                "descricao": "Portrait of Lord Buddha created with money",
                "query_relevance": {
                    "ok": False, "matched_terms": ["money"],
                    "matched_count": 1, "query_term_count": 6,
                    "required_terms": 4, "ratio": 0.167,
                },
            }

            def download(_candidate, _number, _short_id):
                destination.write_bytes(b"fixture image bytes")
                return True, str(destination), {}

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[candidate], [candidate], [], [], []]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[candidate]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 1, "missing": []},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset",
                side_effect=lambda path: {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 1920, "height": 1080},
                },
            ), patch.object(
                media_engine_v2, "_verify_scene_pixels",
                return_value={"status": "BLOCK", "reason": "scene_intent_mismatch"},
            ) as visual_verify, patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE:scene_01:no_verified_asset"):
                    media_engine_v2.acquire_scene(
                        "X", 1,
                        {"query": "bundle of twenty dollar bills ransom money", "must_have": ["money"]},
                        media,
                    )
            visual_verify.assert_called()

    def test_query_relaxation_requires_independent_must_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media = base/"imagens"/"short_X"
            media.mkdir(parents=True)
            destination = media / "scene_01_mock.jpg"
            candidate = {
                "fonte": "Mock", "id": "1", "tipo": "imagem",
                "must_hits": 0, "avoid_hits": 0, "score": 80,
                "descricao": "ship on the ocean",
            }

            def download(_candidate, _number, _short_id):
                destination.write_bytes(b"fixture image bytes")
                return True, str(destination), {}

            with patch.object(
                media_engine_v2.PROVIDER,
                "search",
                side_effect=[[candidate], [candidate], [], [], []],
            ), patch.object(
                media_engine_v2.PROVIDER,
                "prepare",
                return_value=[],
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 0, "total": 1},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset",
                side_effect=lambda path: {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 1920, "height": 1080},
                },
            ), patch.object(
                media_engine_v2, "_verify_scene_pixels",
                return_value={"status": "BLOCK", "reason": "must_visibility_failed"},
            ) as visual_verify, patch.object(
                media_engine_v2,
                "_local_library_asset",
                return_value=None,
            ):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE:scene_01:no_verified_asset"):
                    media_engine_v2.acquire_scene(
                        "X", 1, {"query": "long query", "must_have": ["ship"]}, media
                    )
            visual_verify.assert_called()

            with patch.object(
                media_engine_v2.PROVIDER,
                "search",
                side_effect=[[candidate], [candidate], [], [], []],
            ), patch.object(
                media_engine_v2.PROVIDER,
                "prepare",
                return_value=[],
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 1},
            ), patch.object(
                media_engine_v2.PROVIDER,
                "download",
                return_value=(False, "", {"error_class": "DOWNLOAD_FAILED"}),
            ), patch.object(
                media_engine_v2,
                "_local_library_asset",
                return_value=None,
            ):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_DOWNLOAD_FAILED"):
                    media_engine_v2.acquire_scene(
                        "X", 1, {"query": "long query", "must_have": ["ship"]}, media
                    )

    def test_visual_fallback_checks_next_candidate_after_pixel_rejections(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_04_wikimedia.jpg"
            candidates = [
                {
                    "fonte": "Wikimedia",
                    "id": "scene4-first-false-positive",
                    "tipo": "image",
                    "url": "https://example.test/scene_04_first.jpg",
                    "title": "Vintage Soviet hikers outdoors",
                    "must_hits": 1,
                    "avoid_hits": 0,
                    "score": 90,
                },
                {
                    "fonte": "Wikimedia",
                    "id": "scene4-second-false-positive",
                    "tipo": "image",
                    "url": "https://example.test/scene_04_second.jpg",
                    "title": "Soviet vintage scene outdoors",
                    "must_hits": 1,
                    "avoid_hits": 0,
                    "score": 80,
                },
                {
                    "fonte": "Wikimedia",
                    "id": "scene4-third-valid-candidate",
                    "tipo": "image",
                    "url": "https://example.test/scene_04_third.jpg",
                    "title": "Soviet people",
                    "must_hits": 1,
                    "avoid_hits": 0,
                    "score": 70,
                },
            ]

            def download(candidate, _number, _sid):
                destination.write_bytes(candidate["id"].encode("utf-8"))
                return True, str(destination), {}

            def validate(path):
                path = Path(path)
                return {
                    "sha256": media_engine_v2.sha256(path),
                    "probe": {"width": 1920, "height": 1080},
                }

            blocked = {
                "status": "BLOCK",
                "method": "gemini_image_pixels",
                "reason": "must_visibility_failed",
                "must": [
                    {"anchor": "people", "visible": True, "confidence": 0.97, "evidence": "people are visible"},
                    {"anchor": "winter clothing", "visible": False, "confidence": 0.95, "evidence": "winter clothing is not visible"},
                ],
                "avoid": [],
            }
            passed = {
                "status": "PASS",
                "method": "gemini_image_pixels",
                "must": [
                    {"anchor": "people", "visible": True, "confidence": 0.97, "evidence": "people are visible"},
                    {"anchor": "winter clothing", "visible": True, "confidence": 0.96, "evidence": "heavy winter clothing is visible"},
                ],
                "avoid": [],
            }

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[candidates, candidates, [], [], []]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 2, "missing": ["winter clothing"]},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements",
                side_effect=[blocked, blocked, passed],
            ) as visual_verify:
                result = media_engine_v2.acquire_scene(
                    "X",
                    4,
                    {
                        "query": "group of vintage Soviet skiers walking outdoors",
                        "must_have": ["people", "winter clothing"],
                        "avoid": [],
                    },
                    media,
                )

            self.assertEqual(visual_verify.call_count, 3)
            self.assertEqual(result["asset_id"], "scene4-third-valid-candidate")
            self.assertEqual(result["verification_mode"], "gemini_visual_must")
            self.assertEqual(result["evidence_class"], "visual_model")
            self.assertEqual(result["must_hits"], 2)
            self.assertEqual(result["metadata_must_hits"], 1)
            self.assertEqual(result["visual_verification"]["status"], "PASS")

    def test_visual_fallback_does_not_mutate_rejected_provider_candidates(self):
        candidate = {
            "fonte": "Wikimedia",
            "id": "rejected-without-context",
            "tipo": "image",
            "url": "https://example.test/people_winter.jpg",
            "title": "people in winter clothing",
            "must_hits": 2,
            "avoid_hits": 0,
            "score": 80,
        }
        original = dict(candidate)
        selected = media_engine_v2._visual_fallback_candidates(
            "group of vintage Soviet skiers walking outdoors",
            [candidate],
            must=["people", "winter clothing"],
            limit=2,
        )
        self.assertEqual(selected, [])
        self.assertEqual(candidate, original)

    def test_visual_fallback_rejects_candidates_matching_only_must_terms(self):
        candidate = {
            "fonte": "Wikimedia",
            "id": "must-only-context",
            "tipo": "image",
            "url": "https://example.test/people_winter_clothing.jpg",
            "title": "people in winter clothing",
            "must_hits": 2,
            "avoid_hits": 0,
            "score": 90,
        }
        selected = media_engine_v2._visual_fallback_candidates(
            "group of vintage Soviet skiers walking outdoors",
            [candidate],
            must=["people", "winter clothing"],
            limit=2,
        )
        self.assertEqual(selected, [])

    def test_scene_alternate_query_can_recover_a_relevant_pixel_verified_asset(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_07_wikimedia.jpg"
            primary_query = "wrecked airplane fuselage abandoned in deep snow"
            alternate_query = "isolated plane wreckage in winter landscape"
            primary = {
                "fonte": "Wikimedia",
                "id": "primary-query-mismatch",
                "tipo": "image",
                "url": "https://example.test/unrelated.jpg",
                "title": "Snowy mountain landscape",
                "avoid_hits": 0,
                "score": 50,
            }
            alternate = {
                "fonte": "Wikimedia",
                "id": "alternate-query-match",
                "tipo": "image",
                "url": "https://example.test/airplane-wreckage-snow.jpg",
                "title": "Airplane wreckage in a snowy mountain landscape",
                "avoid_hits": 0,
                "score": 60,
            }
            observed_queries = []

            def search(query, _must, _avoid, **_kwargs):
                observed_queries.append(query)
                if query == primary_query:
                    return [primary]
                if query == alternate_query:
                    return [alternate]
                return []

            def relevance(query, _candidate):
                if query == alternate_query:
                    return {
                        "ok": True,
                        "matched_terms": ["plane", "wreckage", "winter", "landscape"],
                        "matched_count": 4,
                        "query_term_count": 4,
                    }
                return {
                    "ok": False,
                    "matched_terms": ["snow"],
                    "matched_count": 1,
                    "query_term_count": 6,
                }

            def download(candidate, _number, _sid):
                destination.write_bytes(candidate["id"].encode("utf-8"))
                return True, str(destination), {}

            def validate(path):
                path = Path(path)
                return {
                    "sha256": media_engine_v2.sha256(path),
                    "probe": {"width": 1920, "height": 1080},
                }

            passed = {
                "status": "PASS",
                "method": "gemini_image_pixels",
                "must": [
                    {"anchor": "snow", "visible": True, "confidence": 0.97},
                    {"anchor": "airplane wreckage", "visible": True, "confidence": 0.98},
                ],
                "avoid": [],
            }

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=search
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={
                    "hits": 0,
                    "total": 2,
                    "matched": [],
                    "missing": ["snow", "airplane wreckage"],
                },
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_provider_router_v2.query_relevance", side_effect=relevance
            ), patch(
                "media_visual_verifier.verify_image_requirements", return_value=passed
            ) as visual_verify:
                result = media_engine_v2.acquire_scene(
                    "X",
                    7,
                    {
                        "query": primary_query,
                        "must_have": ["snow", "airplane wreckage"],
                        "avoid": [],
                        "alt_queries": [alternate_query],
                    },
                    media,
                )

            self.assertIn(alternate_query, observed_queries)
            self.assertEqual(result["asset_id"], "alternate-query-match")
            self.assertEqual(result["verification_mode"], "gemini_visual_must")
            self.assertEqual(result["visual_verification"]["status"], "PASS")
            visual_verify.assert_called_once()

    def test_strict_metadata_candidate_must_match_full_scene_intent_in_pixels(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_02_wikimedia.jpg"
            query = "empty ocean horizon aerial view"
            candidate = {
                "fonte": "Wikimedia",
                "id": "dolphins-in-ocean",
                "tipo": "image",
                "url": "https://example.test/dolphins.jpg",
                "title": "Pod of spinner dolphins swimming in the Indian ocean",
                "descricao": "Dolphins swimming underwater in the ocean",
                "must_hits": 1,
                "avoid_hits": 0,
                "score": 100,
                "query_relevance": {
                    "ok": True,
                    "matched_terms": ["ocean", "view"],
                    "matched_count": 2,
                    "query_term_count": 5,
                },
            }

            def download(_candidate, _number, _sid):
                destination.write_bytes(b"test image bytes")
                return True, str(destination), {}

            def validate(path):
                return {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 1920, "height": 1080},
                }

            def verify(_path, must, avoid, *, scene_intent=""):
                self.assertEqual(must, ["ocean"])
                self.assertEqual(avoid, ["ship", "boat"])
                self.assertEqual(scene_intent, query)
                return {
                    "status": "BLOCK",
                    "reason": "scene_intent_mismatch",
                    "must": [
                        {"anchor": "ocean", "visible": True, "confidence": 0.98, "evidence": "ocean visible"},
                    ],
                    "avoid": [],
                    "scene_match": {
                        "intent": query,
                        "matches": False,
                        "confidence": 0.98,
                        "evidence": "dolphins underwater, no empty horizon",
                    },
                }

            with patch.object(
                media_engine_v2.PROVIDER, "search", return_value=[candidate]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[candidate]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 1, "matched": ["ocean"], "missing": []},
            ), patch(
                "media_provider_router_v2.query_relevance",
                return_value={
                    "ok": True,
                    "matched_terms": ["ocean", "view"],
                    "matched_count": 2,
                    "query_term_count": 5,
                },
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements", side_effect=verify
            ) as visual_verify:
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE:scene_02:no_verified_asset"):
                    media_engine_v2.acquire_scene(
                        "X",
                        2,
                        {
                            "query": query,
                            "must_have": ["ocean"],
                            "avoid": ["ship", "boat"],
                        },
                        media,
                    )

            visual_verify.assert_called_once()
            self.assertFalse(destination.exists())

    def test_visual_fallback_accepts_only_after_pixel_verification_passes(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media = base / "imagens" / "short_X"
            media.mkdir(parents=True)
            destination = media / "scene_01_wikimedia.jpg"
            candidate = {
                "fonte": "Wikimedia",
                "id": "pixel-fixture",
                "tipo": "image",
                "url": "https://example.test/scene_01.jpg",
                "title": "Torn tent in snow beneath snowy mountains",
                "image_description": "A torn tent in a snowy mountain landscape",
                "descricao": "Torn tent in snow beneath snowy mountains",
                "must_hits": 0,
                "avoid_hits": 0,
                "score": 80,
            }

            def download(_candidate, _number, _sid):
                destination.write_bytes(b"mock image data")
                return True, str(destination), {}

            def validate(path):
                path = Path(path)
                return {
                    "sha256": media_engine_v2.sha256(path),
                    "probe": {"width": 1920, "height": 1080},
                }

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[candidate], [candidate], [], [], []]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 0, "total": 2, "missing": ["torn tent", "snow"]},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements",
                return_value={
                    "status": "PASS",
                    "method": "gemini_image_pixels",
                    "must": [
                        {"anchor": "torn tent", "visible": True, "confidence": 0.97, "evidence": "visible tear"},
                        {"anchor": "snow", "visible": True, "confidence": 0.98, "evidence": "snow on ground"},
                    ],
                    "avoid": [
                        {"anchor": "people", "visible": False, "confidence": 0.97, "evidence": "no people visible"}
                    ],
                },
            ):
                result = media_engine_v2.acquire_scene(
                    "X",
                    1,
                    {
                        "query": "torn vintage canvas tent fabric in snowy mountain landscape",
                        "must_have": ["torn tent", "snow"],
                        "avoid": ["people"],
                    },
                    media,
                )

            self.assertEqual(result["verification_mode"], "gemini_visual_must")
            self.assertEqual(result["evidence_class"], "visual_model")
            self.assertEqual(result["must_hits"], 2)
            self.assertEqual(result["metadata_must_hits"], 0)
            self.assertEqual(result["visual_verification"]["status"], "PASS")

    def test_visual_fallback_blocks_and_deletes_image_when_avoid_is_visible(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media = base / "imagens" / "short_X"
            media.mkdir(parents=True)
            destination = media / "scene_01_wikimedia.jpg"
            candidate = {
                "fonte": "Wikimedia",
                "id": "blocked-pixel-fixture",
                "tipo": "image",
                "url": "https://example.test/scene_01.jpg",
                "title": "Torn tent in snow beneath snowy mountains",
                "image_description": "A torn tent in a snowy mountain landscape",
                "descricao": "Torn tent in snow beneath snowy mountains",
                "must_hits": 0,
                "avoid_hits": 0,
                "score": 80,
            }

            def download(_candidate, _number, _sid):
                destination.write_bytes(b"mock image data")
                return True, str(destination), {}

            def validate(path):
                path = Path(path)
                return {
                    "sha256": media_engine_v2.sha256(path),
                    "probe": {"width": 1920, "height": 1080},
                }

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[candidate], [candidate], [], [], []]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 0, "total": 2, "missing": ["torn tent", "snow"]},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements",
                return_value={"status": "BLOCK", "reason": "avoid_visibility_failed"},
            ):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE"):
                    media_engine_v2.acquire_scene(
                        "X",
                        1,
                        {
                            "query": "torn vintage canvas tent fabric in snowy mountain landscape",
                            "must_have": ["torn tent", "snow"],
                            "avoid": ["people"],
                        },
                        media,
                    )
            self.assertFalse(destination.exists())

    def test_visual_fallback_prioritizes_primary_must_over_background_only_hits(self):
        candidates = [
            {
                "fonte": "Wikimedia", "id": "snow-background", "tipo": "image",
                "url": "https://example.test/snow.jpg",
                "title": "Vintage snow-covered mountain winter landscape with drifting snow",
                "descricao": "Vintage snow-covered mountain winter landscape with drifting snow",
                "must_hits": 1, "avoid_hits": 0, "score": 100,
            },
            {
                "fonte": "Wikimedia", "id": "train-in-winter", "tipo": "image",
                "url": "https://example.test/train.jpg",
                "title": "A vintage train crossing a winter landscape",
                "descricao": "A vintage train crossing a winter landscape",
                "must_hits": 1, "avoid_hits": 0, "score": 50,
            },
        ]
        selected = media_engine_v2._visual_fallback_candidates(
            "vintage train traveling through snow winter landscape",
            candidates,
            must=["train", "snow"],
            limit=5,
        )
        self.assertTrue(selected, "the test candidates should be eligible for pixel verification")
        self.assertEqual(selected[0]["id"], "train-in-winter")
        self.assertLessEqual(len(selected), 5)

    def test_strict_provider_must_hits_are_reverified_against_asset_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            candidate = {
                "fonte": "Wikimedia",
                "id": "forged-must-hits",
                "tipo": "image",
                "url": "https://example.test/documents.jpg",
                "title": "Old paper documents on a table",
                "descricao": "Archival documents and paper pages",
                "must_hits": 1,
                "avoid_hits": 0,
                "score": 100,
                "query_relevance": {
                    "ok": True, "matched_terms": ["ship", "ocean"],
                    "matched_count": 2, "query_term_count": 4,
                    "required_terms": 1, "ratio": 0.5,
                },
            }
            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[candidate], [candidate], [], [], []]
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[candidate]
            ), patch.object(
                media_engine_v2, "_visual_fallback_candidates", return_value=[]
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch.object(
                media_engine_v2.PROVIDER, "download"
            ) as download:
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE"):
                    media_engine_v2.acquire_scene(
                        "X", 1,
                        {"query": "historic ship crossing open ocean", "must_have": ["ship"]},
                        media,
                    )
            download.assert_not_called()


    def test_download_failure_uses_pixel_verified_fallback_before_blocking_scene(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_01_wikimedia.jpg"
            strict_candidate = {
                "fonte": "Wikimedia",
                "id": "strict-bad-download",
                "tipo": "image",
                "url": "https://example.test/strict.jpg",
                "title": "Torn tent in snow beneath snowy mountains",
                "descricao": "Torn tent in snow beneath snowy mountains",
                "must_hits": 2,
                "avoid_hits": 0,
                "score": 95,
            }
            fallback_candidate = {
                "fonte": "Wikimedia",
                "id": "visual-fallback-valid",
                "tipo": "image",
                "url": "https://example.test/fallback.jpg",
                "title": "Torn canvas tent in a mountain landscape",
                "image_description": "A torn canvas tent in a mountain landscape",
                "descricao": "Torn canvas tent in a mountain landscape",
                "must_hits": 1,
                "avoid_hits": 0,
                "score": 80,
            }

            def evidence(candidate, _policy):
                if candidate["id"] == "strict-bad-download":
                    return {"hits": 2, "total": 2, "matched": ["torn tent", "snow"], "missing": []}
                return {"hits": 1, "total": 2, "matched": ["torn tent"], "missing": ["snow"]}

            def download(candidate, _number, _sid):
                if candidate["id"] == "strict-bad-download":
                    return False, "", {"error_class": "VALIDATION_FAILED"}
                destination.write_bytes(b"pixel-verified-fallback")
                return True, str(destination), {}

            def validate(path):
                path = Path(path)
                return {
                    "sha256": media_engine_v2.sha256(path),
                    "probe": {"width": 1920, "height": 1080},
                }

            passed = {
                "status": "PASS",
                "method": "gemini_image_pixels",
                "must": [
                    {"anchor": "torn tent", "visible": True, "confidence": 0.97, "evidence": "torn tent is visible"},
                    {"anchor": "snow", "visible": True, "confidence": 0.96, "evidence": "snow is visible"},
                ],
                "avoid": [
                    {"anchor": "people", "visible": False, "confidence": 0.97, "evidence": "no people visible"}
                ],
            }

            with patch.object(
                media_engine_v2.PROVIDER,
                "search",
                side_effect=[
                    [strict_candidate, fallback_candidate],
                    [strict_candidate, fallback_candidate],
                    [],
                    [],
                    [],
                ],
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[strict_candidate]
            ), patch(
                "media_must_verifier.verified_must", side_effect=evidence
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ) as download_mock, patch.object(
                media_engine_v2, "validate_asset", side_effect=validate
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements", return_value=passed
            ):
                result = media_engine_v2.acquire_scene(
                    "X",
                    1,
                    {
                        "query": "torn vintage canvas tent fabric in snowy mountain landscape",
                        "must_have": ["torn tent", "snow"],
                        "avoid": ["people"],
                    },
                    media,
                )

            self.assertEqual(
                [call.args[0]["id"] for call in download_mock.call_args_list],
                ["strict-bad-download", "visual-fallback-valid"],
            )
            self.assertEqual(result["asset_id"], "visual-fallback-valid")
            self.assertEqual(result["verification_mode"], "gemini_visual_must")
            self.assertEqual(result["visual_verification"]["status"], "PASS")
            self.assertEqual(result["metadata_must_hits"], 1)


    def test_icon_library_artwork_is_rejected_for_documentary_photo_scene(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            icon_candidate = {
                "fonte": "Wikimedia",
                "id": "pinhead-icon",
                "tipo": "image",
                "url": "https://example.test/person-walking.svg.png",
                "title": "Person walking in shelter Pinhead icon",
                "descricao": "Plain black vector icon depicting a person walking",
                "must_hits": 1,
                "avoid_hits": 0,
                "score": 100,
            }
            with patch.object(
                media_engine_v2.PROVIDER, "search",
                side_effect=[[icon_candidate], [icon_candidate], [], [], []],
            ), patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[icon_candidate]
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch.object(
                media_engine_v2.PROVIDER, "download"
            ) as download:
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE"):
                    media_engine_v2.acquire_scene(
                        "X", 7,
                        {
                            "query": "person walking through an old mountain shelter",
                            "must_have": ["person walking"],
                            "avoid": [],
                        },
                        media,
                    )
            download.assert_not_called()

    def test_named_dyatlov_tent_maps_and_incident_maps_are_allowed_but_other_svgs_are_not(self):
        allowed = [
            "Dyatlov pass incident accurate fancy map 3.svg",
            "Dyatlov pass incident accurate fancy map 4.svg",
            "Dyatlov pass incident accurate mountain and tent map 1.svg",
            "Dyatlov pass incident accurate mountain and tent map 2.svg",
        ]
        for title in allowed:
            candidate = {
                "title": title,
                "description": "Dyatlov Pass incident topographic map of the Ural mountains and tent location",
                "tags": ["Dyatlov Pass", "map", "Ural mountains"],
            }
            with self.subTest(title=title):
                self.assertFalse(
                    media_engine_v2._is_non_photographic_asset(
                        candidate, "Dyatlov Pass incident map",
                    )
                )

        unrelated = {
            "title": "Generic Dyatlov map marker icon.svg",
            "description": "Map pin pictogram and location icon",
        }
        self.assertTrue(
            media_engine_v2._is_non_photographic_asset(
                unrelated, "Dyatlov Pass incident map",
            )
        )

    def test_named_dyatlov_commons_svg_map_is_not_misclassified_as_icon_artwork(self):
        candidate = {
            "fonte": "Wikimedia",
            "id": "99448075",
            "title": "Dyatlov pass incident accurate fancy map 2.svg",
            "descricao": "Retrospective topographic map of the Dyatlov Pass incident in the Ural mountains",
            "tags": ["Dyatlov Pass", "map", "Ural mountains"],
            "url": "https://commons.wikimedia.org/wiki/File:Dyatlov_pass_incident_accurate_fancy_map_2.svg",
        }
        self.assertFalse(
            media_engine_v2._is_non_photographic_asset(
                candidate,
                "Dyatlov pass incident accurate fancy map 2.svg",
            )
        )

    def test_unrelated_svg_maps_and_svg_icons_remain_rejected(self):
        unrelated_map = {
            "title": "Generic Ural mountain map.svg",
            "description": "A vector map of a mountain region",
        }
        icon = {
            "title": "Dyatlov Pass location pin icon.svg",
            "description": "Pictogram and map marker icon",
        }
        self.assertTrue(
            media_engine_v2._is_non_photographic_asset(
                unrelated_map, "Ural mountain map"
            )
        )
        self.assertTrue(
            media_engine_v2._is_non_photographic_asset(
                icon, "Dyatlov Pass incident map",
            )
        )

    def test_icon_assets_are_allowed_when_the_scene_explicitly_requests_icons(self):
        candidate = {
            "title": "Simple black icon of a walking person",
            "descricao": "Vector pictogram",
        }
        self.assertFalse(
            media_engine_v2._is_non_photographic_asset(candidate, "minimal walking person icon")
        )


    def test_targeted_visual_search_composes_object_and_setting_anchors(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "vintage passenger train traveling through snow",
            ["train", "snow", "tracks"],
        )
        self.assertLessEqual(len(queries), 3)
        self.assertIn("snowy train tracks vintage passenger traveling", queries)
        self.assertIn("train in snow tracks vintage passenger traveling", queries)

    def test_targeted_visual_search_prioritizes_fog_over_dark_water(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "thick fog and dark water over ocean at night",
            ["thick fog", "dark water"],
        )
        self.assertLessEqual(len(queries), 3)
        lowered = [query.casefold() for query in queries]
        self.assertTrue(any("fog" in query and "water" in query for query in lowered))
        self.assertTrue(any("misty dark ocean" in query or "dense fog over open water" in query for query in lowered))

    def test_targeted_visual_search_preserves_cessna_propeller_and_ocean_intent(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "Cessna 182 airplane flying over Bass Strait ocean",
            ["aircraft"],
            avoid=["modern jet", "commercial airliner"],
        )
        self.assertLessEqual(len(queries), 3)
        lowered = [query.casefold() for query in queries]
        self.assertIn(
            "cessna 182 single engine propeller aircraft in flight over bass strait ocean",
            lowered,
        )
        self.assertTrue(any("propeller" in query and "cessna" in query for query in lowered))
        self.assertTrue(any("ocean" in query or "water" in query for query in lowered))

    def test_targeted_visual_search_prefers_archival_steam_train_when_modern_trains_are_avoided(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "vintage train traveling through snow landscape",
            ["train"],
            avoid=["high speed train"],
        )
        self.assertTrue(queries)
        self.assertLessEqual(len(queries), 3)
        self.assertIn("steam locomotive", " ".join(queries).casefold())
        self.assertTrue(all("high speed train" not in query.casefold() for query in queries))

    def test_targeted_visual_search_rephrases_single_must_when_already_in_query(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "dark medieval stone prison tower interior",
            ["tower"],
        )
        self.assertLessEqual(len(queries), 3)
        self.assertTrue(queries)
        self.assertTrue(any("tower" in query and "prison" in query and "interior" in query for query in queries))
        self.assertTrue(all(query.casefold() != "dark medieval stone prison tower interior" for query in queries))

    def test_targeted_visual_search_searches_unknown_script_when_english_alphabet_is_avoided(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "strange handwriting symbols on aged parchment paper",
            ["text"],
            avoid=["alphabet english"],
        )
        self.assertLessEqual(len(queries), 3)
        self.assertTrue(queries)
        self.assertTrue(any(
            any(term in query.casefold() for term in ("unreadable", "cryptic", "unknown writing system"))
            for query in queries
        ), queries)
        self.assertTrue(
            any("unreadable" in query.casefold() or "cryptic" in query.casefold() for query in queries[:2]),
            queries,
        )

    def test_targeted_visual_search_recovers_backpacks_in_snowy_wilderness(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "hikers walking with backpacks in snowy wilderness",
            ["backpack"],
            avoid=["swimming pool", "urban street"],
        )
        self.assertLessEqual(len(queries), 3)
        lowered = " ".join(queries).casefold()
        self.assertIn("hikers walking with backpacks through snowy wilderness", lowered)
        self.assertIn("backpacking hikers trekking through snow covered wilderness", lowered)

    def test_targeted_visual_search_prioritizes_historical_ski_photographs(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "group of soviet hikers in winter gear walking through snowy mountain landscape",
            ["skiers", "snow"],
            avoid=["cartoon", "illustration", "text", "modern gear"],
        )
        lowered = [query.casefold() for query in queries]
        self.assertLessEqual(len(queries), 3)
        self.assertIn(
            "archival black and white photograph of soviet skiers in snowy mountains",
            lowered,
        )
        self.assertTrue(any("ski expedition" in query for query in lowered))
        self.assertTrue(any("photograph" in query for query in lowered))

    def test_targeted_visual_search_prioritizes_anonymous_aircraft_control_closeups(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "pilot hand reaching to press button on aircraft control panel",
            ["hand", "control switch"],
            avoid=["animation", "face", "pilot identity"],
        )
        self.assertEqual(len(queries), 3)
        self.assertEqual(
            queries[0],
            "close-up hand pressing a button on an aircraft cockpit control panel",
        )
        self.assertIn("control switch", queries[1])
        self.assertIn("no face visible", queries[2])

    def test_visual_verification_attempt_budget_is_bounded_at_eight(self):
        self.assertEqual(media_engine_v2.MAX_VISUAL_VERIFICATION_ATTEMPTS, 8)

    def test_targeted_visual_search_queries_missing_must_with_context(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "plotting course on aeronautical navigation map",
            ["map", "pencil"],
        )
        self.assertEqual(
            queries,
            ["pencil plotting course aeronautical navigation"],
        )

    def test_complete_metadata_does_not_skip_distinct_targeted_visual_searches(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_03_wikimedia.jpg"
            candidate = {
                "fonte": "Wikimedia",
                "id": "aircraft-over-water",
                "tipo": "image",
                "url": "https://example.test/aircraft-over-water.jpg",
                "title": "Small propeller aircraft in flight",
                "descricao": "Small propeller aircraft in flight",
                "must_hits": 1,
                "avoid_hits": 0,
                "score": 90,
            }

            queries = [
                [candidate],  # original scene query
                [],            # first scene-director alternate
                [],            # second scene-director alternate
                [],            # first unique targeted variant
                [],            # second unique targeted variant
            ]

            def download(_candidate, _number, _sid):
                destination.write_bytes(b"mock image data")
                return True, str(destination), {}

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=queries
            ) as search, patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[candidate]
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 1, "total": 1, "matched": ["aircraft"], "missing": []},
            ), patch(
                "media_provider_router_v2.query_relevance",
                return_value={
                    "ok": True,
                    "matched_terms": ["aircraft", "propeller", "ocean"],
                    "matched_count": 3,
                    "query_term_count": 5,
                },
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset",
                side_effect=lambda path: {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 1920, "height": 1080},
                },
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements",
                return_value={"status": "BLOCK", "reason": "scene_intent_mismatch"},
            ):
                with self.assertRaisesRegex(RuntimeError, "MEDIA_INCOMPLETE:scene_03:no_verified_asset"):
                    media_engine_v2.acquire_scene(
                        "X",
                        3,
                        {
                            "query": "small propeller aircraft flying over ocean",
                            "must_have": ["aircraft"],
                            "avoid": ["commercial airliner", "jet"],
                            "alt_queries": [
                                "propeller flying ocean aircraft",
                                "small propeller plane over sea",
                            ],
                        },
                        media,
                    )

            search_queries = [call.args[0] for call in search.call_args_list]
            self.assertEqual(len(search_queries), 5)
            self.assertIn("aircraft propeller flying ocean", search_queries)
            self.assertIn("small aircraft propeller flying ocean", search_queries)

    def test_targeted_visual_search_recovers_asset_only_after_pixel_verification(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "media"
            media.mkdir()
            destination = media / "scene_06_wikimedia.jpg"
            candidate = {
                "fonte": "Wikimedia",
                "id": "targeted-map-pencil",
                "tipo": "image",
                "url": "https://example.test/aeronautical-map-pencil.jpg",
                "title": "Aeronautical navigation chart with pencil",
                "descricao": "Aeronautical navigation chart with pencil",
                "must_hits": 0,
                "avoid_hits": 0,
                "score": 50,
            }

            def download(item, _number, _sid):
                destination.write_bytes(item["id"].encode("utf-8"))
                return True, str(destination), {}

            passed = {
                "status": "PASS",
                "method": "gemini_image_pixels",
                "must": [
                    {"anchor": "map", "visible": True, "confidence": 0.97},
                    {"anchor": "pencil", "visible": True, "confidence": 0.96},
                ],
                "avoid": [],
            }

            with patch.object(
                media_engine_v2.PROVIDER, "search", side_effect=[[], [], [candidate]]
            ) as search, patch.object(
                media_engine_v2.PROVIDER, "prepare", return_value=[]
            ), patch(
                "media_provider_router_v2.query_relevance",
                return_value={
                    "ok": True,
                    "matched_terms": ["aeronautical", "navigation", "map", "pencil"],
                    "matched_count": 4,
                },
            ), patch(
                "media_must_verifier.verified_must",
                return_value={"hits": 0, "total": 2, "matched": [], "missing": ["map", "pencil"]},
            ), patch.object(
                media_engine_v2.PROVIDER, "download", side_effect=download
            ), patch.object(
                media_engine_v2, "validate_asset",
                side_effect=lambda path: {
                    "sha256": media_engine_v2.sha256(Path(path)),
                    "probe": {"width": 1920, "height": 1080},
                },
            ), patch.object(
                media_engine_v2, "_local_library_asset", return_value=None
            ), patch(
                "media_visual_verifier.verify_image_requirements", return_value=passed
            ):
                result = media_engine_v2.acquire_scene(
                    "X",
                    6,
                    {
                        "query": "plotting course on aeronautical navigation map",
                        "must_have": ["map", "pencil"],
                        "avoid": ["tablet", "neon light"],
                    },
                    media,
                )

            self.assertEqual(
                search.call_args_list[2].args[0],
                "pencil plotting course aeronautical navigation",
            )
            self.assertEqual(result["asset_id"], "targeted-map-pencil")
            self.assertEqual(result["verification_mode"], "gemini_visual_must")
            self.assertEqual(result["visual_verification"]["status"], "PASS")

    def test_targeted_map_search_uses_archival_catalog_synonyms(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "historic British countryside map 1926",
            ["map"],
        )
        self.assertEqual(
            [query.lower() for query in queries],
            [
                "antique map historic british countryside 1926",
                "historical map historic british countryside 1926",
                "old map historic british countryside 1926",
            ],
        )

    def test_targeted_visual_search_recovers_airplane_under_dark_clouds(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "small airplane under dark clouds near the horizon",
            ["airplane", "dark clouds", "horizon"],
            avoid=["daylight", "modern commercial jet"],
        )
        self.assertEqual(len(queries), 3)
        lowered = [query.casefold() for query in queries]
        self.assertIn(
            "small airplane flying beneath dark storm clouds over distant horizon",
            lowered,
        )
        self.assertIn(
            "propeller aircraft in flight under dark clouds above horizon",
            lowered,
        )
        self.assertIn(
            "airplane silhouette against storm clouds and distant horizon",
            lowered,
        )

    def test_targeted_visual_search_recovers_light_aircraft_over_ocean_at_night(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "single engine propeller airplane flying over dark ocean at night",
            ["airplane", "ocean"],
            avoid=["daylight", "commercial airliner", "unrelated event"],
        )
        self.assertEqual(len(queries), 3)
        lowered = [query.casefold() for query in queries]
        self.assertIn("small propeller aircraft flying over open ocean at night", lowered)
        self.assertIn("light single engine airplane over dark sea at night", lowered)
        self.assertIn("single engine plane in flight above ocean at night", lowered)

    def test_mary_celeste_rhetorical_hook_uses_named_historical_engraving(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "used_topic_X.txt").write_text(
                "O mistério do Mary Celeste", encoding="utf-8"
            )
            scene_map = {
                "scenes": [{
                    "scene": 1,
                    "segment": (
                        "Por que toda a tripulação abandonou subitamente um navio "
                        "em perfeitas condições no meio do oceano?"
                    ),
                    "query": "abandoned merchant brig sailing ship on open ocean",
                    "must_have": [],
                    "avoid": ["wrong person", "unrelated event"],
                }]
            }
            (routes / "scene_map_X.json").write_text(
                json.dumps(scene_map), encoding="utf-8"
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(scenes[0]["query"], "Mary Celeste engraving")
        self.assertEqual(scenes[0]["must_have"], ["ship", "Mary Celeste"])
        self.assertEqual(scenes[0]["main_subject"], "Mary Celeste brigantine (historical engraving)")
        self.assertIn("1870", scenes[0]["visual_evidence_note"])
        self.assertIn("not a photograph", scenes[0]["visual_evidence_note"])
        self.assertIn("Mary Celeste as Amazon brigantine 1861 painting", scenes[0]["alt_queries"])
        self.assertEqual(
            scenes[0]["era"],
            "1870–1890 retrospective engraving related to the 1872 Mary Celeste case",
        )



class ElisaLamCoronerReportNormalizationTests(unittest.TestCase):
    def test_elisa_lam_ruling_document_uses_named_county_coroner_report(self):
        scene = {
            "segment": "e classificou a morte como acidental.",
            "query": "official government document paper form",
            "must_have": ["paper"],
            "avoid": ["handcuffs", "police tape"],
            "visual_mode": "document",
        }
        result = media_engine_v2._normalize_elisa_lam_coroner_report_visual_query(
            scene, "The disappearance and death of Elisa Lam at Hotel Cecil"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Autopsy Report of Elisa Lam")
        self.assertEqual(scene["must_have"], ["document"])
        self.assertEqual(scene["era"], "2013")
        self.assertEqual(scene["location"], "Los Angeles County, California")
        self.assertIn("opening page", scene["main_subject"])
        self.assertIn("not be treated as visual proof", scene["visual_evidence_note"])
        self.assertIn("License review needed", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["handcuffs", "police tape"])
        self.assertEqual(result["reason"], "ELISA_LAM_CASE_USES_IDENTIFIED_COUNTY_CORONER_REPORT")

    def test_elisa_lam_report_normalization_does_not_touch_generic_document_scenes(self):
        scene = {
            "segment": "The committee classified the result as accidental.",
            "query": "official government document paper form",
            "must_have": ["paper"],
            "avoid": [],
            "visual_mode": "document",
        }
        result = media_engine_v2._normalize_elisa_lam_coroner_report_visual_query(
            scene, "History of public administration"
        )
        self.assertIsNone(result)
        self.assertEqual(scene["query"], "official government document paper form")
        self.assertEqual(scene["must_have"], ["paper"])

    def test_elisa_lam_report_targeted_search_prefers_the_identified_primary_source(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "Autopsy Report of Elisa Lam",
            ["document"],
            scene_context=(
                "Narration: e classificou a morte como acidental. "
                "Topic: The disappearance and death of Elisa Lam at Hotel Cecil"
            ),
        )
        self.assertEqual(
            queries,
            [
                "Autopsy Report of Elisa Lam",
                "Elisa Lam County of Los Angeles Coroner autopsy report 2013",
                "County of Los Angeles Coroner Elisa Lam report 21 February 2013",
            ],
        )


class TargetedMaryCelesteSearchTests(unittest.TestCase):
    def test_named_mary_celeste_vessel_uses_identified_historical_artwork_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "Mary Celeste engraving",
            ["ship", "Mary Celeste"],
            scene_context=(
                "Scene: a crew abandoned a merchant brig sailing in the open ocean. "
                "ASSUNTO: O mistério do Mary Celeste"
            ),
        )
        self.assertEqual(
            queries,
            [
                "Mary Celeste engraving",
                "Mary Celeste as Amazon brigantine 1861 painting",
                "Mary Celeste merchant brigantine historical illustration 1870 1890",
            ],
        )


class TargetedDancingPlagueSearchTests(unittest.TestCase):
    def test_strasbourg_dancing_plague_scene_searches_known_retrospective_artwork(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "crowd of people dancing in medieval street over weeks",
            ["crowd"],
            scene_context=(
                "Scene: quando entre 50 e 400 pessoas começaram a dançar ao longo de semanas. "
                "\nASSUNTO: A dança de São Vito de 1518"
            ),
        )
        self.assertEqual(
            queries,
            [
                "Danse Saint Guy 1518 Charles Spindler 1893 lithograph",
                "La Danse de Saint-Guy Strasbourg Charles Spindler 1893 lithographie",
                "Dancing Plague of 1518 Strasbourg historical lithograph Charles Spindler",
            ],
        )

    def test_generic_dancing_crowd_does_not_trigger_dancing_plague_searches(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "crowd of people dancing in a medieval street over weeks",
            ["crowd"],
            scene_context="Scene: a festival crowd dancing for weeks",
        )
        self.assertFalse(any("Charles Spindler" in query for query in queries))


class TargetedDyatlovLandmarkSearchTests(unittest.TestCase):
    def test_kholat_syakh_mountain_scene_uses_named_location_searches(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "Kholat Syakhl mountain landscape documentary context",
            [],
            scene_context=(
                "Scene: na montanha Kholat Syakhl cujo nome mansi significa Montanha dos Mortos "
                "\nASSUNTO: O Caso do Passo Dyatlov"
            ),
        )
        self.assertEqual(
            queries,
            [
                "Зимний уральский лес.jpg",
                "Winter forest in the Northern Urals Mount Shudya-Pendysh",
                "Mount Shudya-Pendysh trees in snow Northern Urals",
            ],
        )


    def test_dyatlov_ural_winter_location_without_named_landmark_uses_event_specific_searches(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "snowy Ural mountains northern slope wilderness winter",
            [],
            scene_context="ASSUNTO: O Caso do Passo Dyatlov",
        )
        self.assertEqual(
            queries,
            [
                "Mountain lakes and clouds over snowy peaks in Urals.jpg",
                "snowy mountain peaks Saranpaul Khanty Mansi Russia",
                "Prepolar Urals snowy mountain peaks landscape",
            ],
        )


    def test_dyatlov_ural_winter_scene_uses_attributed_commons_geographic_context(self):
        scene = {
            "query": "remote Ural mountains snowy slope severe winter blizzard",
            "segment": "O Incidente do Passo Dyatlov aconteceu ao norte dos montes Urais.",
            "visual_mode": "environment",
            "avoid": ["city", "summer"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Mountain lakes and clouds over snowy peaks in Urals.jpg",
        )
        self.assertEqual(scene["location"], "Prepolar Urals near Saranpaul, Khanty-Mansi Autonomous Okrug, Russia")
        self.assertEqual(scene["era"], "6 April 2007; modern geographic context, not a 1959 archival photograph")
        self.assertIn("licensed CC BY 2.0", scene["visual_evidence_note"])
        self.assertIn("not as a photograph of Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["city"])
        self.assertTrue(any("seasonal preference" in item.casefold() for item in scene["preferred_visuals"]))
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_CONTEXT_USES_ATTRIBUTED_PREPOLAR_URALS_LANDSCAPE",
        )

    def test_dyatlov_frosted_pine_scene_uses_distinct_attributed_southern_ural_photo(self):
        scene = {
            "query": "frost covered dead pine tree branches in winter storm",
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "visual_mode": "abstract_context",
            "main_subject": "frost covered pine branches",
            "environment": "sub-arctic forest edge",
            "location": "Kholat Syakhl slopes",
            "era": "",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Ural Mountains Winter woods (31809134610).jpg",
        )
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Ural Mountains Winter woods (31809134610).jpg",
        )
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("not the night of 2 February 1959", scene["visual_evidence_note"])
        self.assertIn("Southern Urals", scene["location"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_FROSTED_PINE_CONTEXT_USES_DISTINCT_ATTRIBUTED_SOUTHERN_URAL_WINTER_WOODS_PHOTO",
        )
        self.assertNotEqual(
            scene["query"],
            "Ural Mountains Winter woods (32146194856).jpg",
        )
        self.assertNotEqual(
            scene["query"],
            "Ural Mountains Winter woods (32066082561).jpg",
        )

    def test_dyatlov_truncated_cyrillic_kholat_syakh_scene_uses_regional_winter_photo(self):
        # Mirrors the actual FIRST_VIDEO scene-map output where the location
        # is split and the segment ends before "Montanha dos Mortos".
        scene = {
            "scene": 5,
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "query": "ancient mansi indigenous snow covered wilderness signs",
            "must_have": [],
            "visual_mode": "abstract_context",
            "shot_type": "detail",
            "main_subject": "documentary context",
            "environment": "",
            "location": "",
            "era": "",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Ural Mountains Winter woods (31809134610).jpg")
        self.assertEqual(
            scene["alt_queries"][0],
            "File:Ural Mountains Winter woods (31809134610).jpg",
        )
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("54.522675, 58.834191", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("not an image of Mansi carved symbols", scene["visual_evidence_note"])
        self.assertIn("not the 1959 expedition", scene["visual_evidence_note"])
        self.assertIn("Baysakalovo", scene["location"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_TRUNCATED_KHOLAT_SCENE_USES_DISTINCT_ATTRIBUTED_SOUTHERN_URAL_PHOTO",
        )
        self.assertEqual(scene["shot_type"], "wide")
        self.assertEqual(scene["main_subject"], "snow-covered winter woods in the Southern Ural Mountains")

    def test_truncated_kholat_syakh_text_does_not_trigger_for_unrelated_topic(self):
        scene = {
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "query": "ancient mansi indigenous snow covered wilderness signs",
            "visual_mode": "abstract_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "generic cultural geography documentary"
        )
        self.assertIsNone(result)

    def test_frosted_pine_scene_normalization_is_scoped_to_dyatlov_context(self):
        scene = {
            "query": "frost covered dead pine tree branches in winter storm",
            "segment": "A cold forest edge during winter.",
            "visual_mode": "abstract_context",
            "main_subject": "frost covered pine branches",
            "environment": "sub-arctic forest edge",
            "location": "Kholat Syakhl slopes",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "generic winter documentary"
        )
        self.assertIsNone(result)

    def test_dyatlov_night_ural_scene_uses_distinct_attributed_winter_woods_photo(self):
        scene = {
            "query": "dark snowy Ural mountains winter night landscape",
            "segment": "montes Urais na antiga União Soviética na noite de",
            "visual_mode": "environment",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Ural Mountains Winter woods (32146194856).jpg")
        self.assertEqual(scene["alt_queries"][0], "File:Ural Mountains Winter woods (32146194856).jpg")
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("the night of 2 February 1959", scene["visual_evidence_note"])
        self.assertIn("Southern Urals", scene["location"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_NIGHT_CONTEXT_USES_DISTINCT_ATTRIBUTED_URAL_WINTER_WOODS_PHOTO",
        )
        searches = media_engine_v2._targeted_visual_search_queries(
            scene["query"],
            scene.get("must_have", []),
            scene_context=f"Scene: {scene['segment']}\nASSUNTO: Incidente do Passo Dyatlov",
        )
        self.assertEqual(searches, scene["alt_queries"])

    def test_dyatlov_blizzard_forest_scene_uses_second_distinct_attributed_photo(self):
        scene = {
            "query": "heavy snowstorm blizzard in remote Ural mountain forest",
            "segment": "fora fugindo a pé sob forte nevasca sem que",
            "visual_mode": "environment",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Ural Mountains Winter woods (32066082561).jpg")
        self.assertEqual(scene["alt_queries"][0], "File:Ural Mountains Winter woods (32066082561).jpg")
        self.assertIn("Alex Alishevskikh", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("not a blizzard", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_BLIZZARD_CONTEXT_USES_DISTINCT_ATTRIBUTED_URAL_WINTER_WOODS_PHOTO",
        )
        searches = media_engine_v2._targeted_visual_search_queries(
            scene["query"],
            scene.get("must_have", []),
            scene_context=f"Scene: {scene['segment']}\nASSUNTO: Incidente do Passo Dyatlov",
        )
        self.assertEqual(searches, scene["alt_queries"])

    def test_dyatlov_kholat_scene_uses_attributed_northern_ural_regional_context(self):
        scene = {
            "query": "Kholat Syakhl mountain snowy slope winter",
            "segment": "Kholat Syakhl in the northern Urals",
            "visual_mode": "location",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Зимний уральский лес.jpg")
        self.assertEqual(scene["alt_queries"], [
            "Зимний уральский лес",
            "Winter forest in the Northern Urals",
            "Mount Shudya-Pendysh trees in snow Northern Urals",
        ])
        self.assertEqual(scene["location"], "Mount Shudya-Pendysh, Northern Urals, Russia; regional context only, not Kholat Syakhl")
        self.assertEqual(scene["era"], "6 January 2022; modern regional scenery, not the 1959 expedition")
        self.assertIn("Dendaris", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_KHOLAT_SCENE_USES_ATTRIBUTED_NORTHERN_URAL_REGIONAL_PHOTO",
        )

    def test_dyatlov_memorial_scene_uses_identified_public_domain_group_grave(self):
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
        self.assertEqual(scene["query"], "Фото членов тургруппы Игоря Дятлова.jpg")
        self.assertEqual(scene["must_have"], [])
        self.assertIn("Dmitry Nikishin", scene["visual_evidence_note"])
        self.assertIn("11 June 2012", scene["visual_evidence_note"])
        self.assertIn("public domain", scene["visual_evidence_note"])
        self.assertIn("nine portrait plaques", scene["visual_evidence_note"])
        self.assertIn("not a cross", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["happy people"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_MEMORIAL_SCENE_USES_IDENTIFIED_PUBLIC_DOMAIN_GROUP_GRAVE_PHOTO",
        )

    def test_memorial_cross_normalization_is_scoped_to_dyatlov(self):
        scene = {
            "query": "memorial cross in snowy mountains",
            "segment": "Nine hikers died in the mountains.",
            "visual_mode": "evidence",
            "must_have": ["cross"],
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_memorial_cross_scene(
                scene, "another unrelated event"
            )
        )

    def test_dyatlov_mansi_written_language_scene_uses_attributed_wiktionary_header(self):
        scene = {
            "query": "handwritten Mansi indigenous script translation sign",
            "segment": "Syakhl Холат Сяхл cujo nome em mansi significa Montanha dos",
            "visual_mode": "abstract_context",
        }
        result = media_engine_v2._normalize_dyatlov_mansi_language_text_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Mansi Wiktionary.png")
        self.assertEqual(
            scene["alt_queries"],
            [
                "Mansi Wiktionary page header",
                "Mansi written language Cyrillic text sample",
                "Mansi language dictionary header",
            ],
        )
        self.assertIn("Ewithu", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("not a sign at Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("does not prove the etymology", scene["visual_evidence_note"])
        self.assertEqual(scene["visual_mode"], "document_context")
        self.assertEqual(
            result["reason"],
            "DYATLOV_MANSI_SCENE_USES_ATTRIBUTED_CONTEMPORARY_WRITTEN_LANGUAGE_SAMPLE",
        )

    def test_mansi_written_language_normalization_does_not_apply_to_unrelated_topic(self):
        scene = {
            "query": "handwritten Mansi indigenous script translation sign",
            "segment": "A sign in Mansi language.",
            "visual_mode": "abstract_context",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_mansi_language_text_scene(
                scene, "outro caso histórico"
            )
        )

    def test_dyatlov_mansi_mountain_of_dead_scene_uses_distinct_prepolar_urals_photo(self):
        scene = {
            "query": "bleak desolate snowy Ural mountain peak winter wind",
            "segment": "mansi significa Montanha dos Mortos O passo de montanha",
            "visual_mode": "abstract_context",
            "avoid": ["wrong person", "unrelated event", "summer"],
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Приполярный Урал зимой.jpg")
        self.assertEqual(scene["location"], "Yugyd Va National Park, Komi Republic, Russia; regional context only, not Kholat Syakhl")
        self.assertEqual(scene["era"], "20 March 2021; modern regional winter scenery, not the 1959 expedition")
        self.assertIn("Aysa t", scene["visual_evidence_note"])
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])
        self.assertTrue(any("seasonal preference" in x.casefold() for x in scene["preferred_visuals"]))
        self.assertEqual(
            result["reason"],
            "DYATLOV_MANSI_MOUNTAIN_OF_DEAD_SCENE_USES_ATTRIBUTED_PREPOLAR_URAL_PHOTO",
        )


        unrelated = {
            "query": "remote Ural mountains snowy slope winter",
            "segment": "A remote mountain landscape",
            "visual_mode": "environment",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_ural_winter_scene(
                unrelated, "outro caso histórico"
            )
        )


    def test_dyatlov_ural_map_overview_uses_distinct_attributed_commons_map(self):
        scene = {
            "query": "aerial view of Ural mountains snowy landscape winter high contrast map light background clear readable labels",
            "segment": "Incidente do Passo Dyatlov foi um acontecimento que resultou na",
            "visual_mode": "map_context",
            "shot_type": "wide",
            "must_have": [],
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 1.svg",
        )
        self.assertEqual(
            scene["alt_queries"],
            [
                "File:Dyatlov pass incident accurate fancy map 1.svg",
                "Dyatlov pass incident accurate fancy map 1",
            ],
        )
        self.assertIn("CC BY 2.5", scene["visual_evidence_note"])
        self.assertIn("JAXA ASTER", scene["visual_evidence_note"])
        self.assertIn("not as independent proof", scene["visual_evidence_note"])
        self.assertEqual(scene["must_have"], ["map", "dyatlov"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_OVERVIEW_COMMONS_MAP",
        )

    def test_dyatlov_ural_topographic_map_uses_distinct_detailed_commons_map(self):
        scene = {
            "query": "topographic map of Ural mountains Dyatlov pass region high contrast map light background clear readable labels",
            "segment": "ocorreu é chamado de Passo Dyatlov",
            "visual_mode": "map_context",
            "shot_type": "overhead",
            "must_have": [],
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 4.svg",
        )
        self.assertEqual(
            scene["alt_queries"],
            [
                "File:Dyatlov pass incident accurate fancy map 4.svg",
                "Dyatlov pass incident accurate fancy map 4",
            ],
        )
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("cedar", scene["visual_evidence_note"])
        self.assertIn("ravine", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_SECTION_DETAIL_MAP",
        )

    def test_dyatlov_pass_marker_uses_a_distinct_attributed_incident_map(self):
        scene = {
            "query": "mountain pass marker Dyatlov Pass Ural mountains high contrast map",
            "segment": "A montanha ganhou o nome de Passo Dyatlov.",
            "visual_mode": "map_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 3.svg",
        )
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("map of the Dyatlov Pass incident", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_INCIDENT_OVERVIEW_MAP",
        )

    def test_dyatlov_abandoned_tent_scene_uses_distinct_attributed_tent_location_map(self):
        scene = {
            "query": "torn canvas tent fabric harsh winter weather",
            "segment": "esquiadores rasgaram suas barracas de dentro para fora fugindo",
            "visual_mode": "human_context",
        }
        result = media_engine_v2._normalize_dyatlov_tent_location_map_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate mountain and tent map 1.svg",
        )
        self.assertEqual(scene["must_have"], ["map", "dyatlov"])
        self.assertEqual(scene["visual_mode"], "map_context")
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("not a photograph of the recovered tent", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_TENT_SCENE_USES_ATTRIBUTED_MOUNTAIN_AND_TENT_LOCATION_MAP",
        )

    def test_dyatlov_map_section_uses_distinct_licensed_map_four(self):
        scene = {
            "query": "topographic map section Dyatlov Pass Ural mountains high contrast map",
            "segment": "A section of the pass map.",
            "visual_mode": "map_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 4.svg",
        )
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertIn("cedar, ravine", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_SECTION_DETAIL_MAP",
        )

    def test_dyatlov_pass_trail_scene_uses_verified_zyuratkul_ridge_photo(self):
        scene = {
            "query": "mountain pass snow trail Ural mountains",
            "segment": "Mortos. Desde então o passo de montanha onde o incidente ocorreu",
            "visual_mode": "location",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "Зимний Зюраткуль.jpg")
        self.assertIn("Anastasia", scene["visual_evidence_note"])
        self.assertIn("Nastesha", scene["visual_evidence_note"])
        self.assertIn("24 December 2020", scene["visual_evidence_note"])
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("snow-covered rocky ridge", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("Ural Mountains, Russia", scene["location"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_PASS_SCENE_USES_VISUALLY_VERIFIED_ZYURATKUL_WINTER_RIDGE_PHOTO",
        )

    def test_dyatlov_pass_trail_scene_inherits_ural_context_from_topic(self):
        scene = {
            "query": "remote mountain pass covered in deep winter snow",
            "segment": "Desde então o passo de montanha onde o incidente ocorreu",
            "visual_mode": "location",
        }
        result = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertIsNotNone(result)
        self.assertEqual(scene["query"], "Зимний Зюраткуль.jpg")
        self.assertIn("CC BY 4.0", scene["visual_evidence_note"])
        self.assertIn("modern Ural winter-landscape reference", scene["visual_evidence_note"])
        self.assertIn("not Kholat Syakhl", scene["visual_evidence_note"])
        self.assertIn("not the Dyatlov Pass route", scene["visual_evidence_note"])
        self.assertIn("not a photograph of the 1959 expedition", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_PASS_SCENE_USES_VISUALLY_VERIFIED_ZYURATKUL_WINTER_RIDGE_PHOTO",
        )

    def test_dyatlov_named_pass_map_does_not_require_ural_word_in_query(self):
        scene = {
            "query": "topographic map of Dyatlov Pass region winter high contrast map light background clear readable labels",
            "segment": "Topographic map of the pass region.",
            "visual_mode": "map_context",
        }
        result = media_engine_v2._normalize_dyatlov_ural_map_visual_query(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(
            scene["query"],
            "Dyatlov pass incident accurate fancy map 4.svg",
        )
        self.assertEqual(scene["must_have"], ["map", "dyatlov"])
        self.assertIn("CC BY-SA 4.0", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_URAL_MAP_USES_ATTRIBUTED_SECTION_DETAIL_MAP",
        )

    def test_dyatlov_map_normalization_does_not_apply_to_unrelated_topics(self):
        scene = {
            "query": "topographic map of Ural mountains and snowy slope",
            "segment": "A remote mountain range.",
            "visual_mode": "map_context",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_ural_map_visual_query(
                scene, "outro caso histórico"
            )
        )

    def test_dyatlov_ski_equipment_scene_uses_attributed_january_1958_portrait(self):
        scene = {
            "query": "vintage 1950s Soviet skiers resting winter camp",
            "segment": "The group prepared for the harsh winter route.",
            "visual_mode": "object_detail",
        }
        result = media_engine_v2._normalize_dyatlov_historic_ski_equipment_scene(
            scene, "Incidente do Passo Dyatlov"
        )
        self.assertEqual(scene["query"], "51906749096")
        self.assertEqual(scene["alt_queries"][0], "Igor Dyatlov 51906749096")
        self.assertEqual(scene["must_have"], ["person"])
        self.assertEqual(scene["visual_mode"], "human_context")
        self.assertEqual(scene["era"], "January 1958")
        self.assertIn("CC BY-SA 2.0", scene["visual_evidence_note"])
        self.assertIn("does not document the skis or boots", scene["visual_evidence_note"])
        self.assertEqual(
            result["reason"],
            "DYATLOV_SKI_SCENE_USES_ATTRIBUTED_JANUARY_1958_PORTRAIT_CONTEXT",
        )

    def test_dyatlov_ski_equipment_portrait_normalization_is_scoped(self):
        unrelated = {
            "query": "historic mountaineering skis and boots vintage equipment",
            "segment": "A winter expedition.",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_historic_ski_equipment_scene(
                unrelated, "history of mountaineering"
            )
        )
        non_equipment_scene = {
            "query": "winter expedition group walking through snowy mountains",
            "segment": "A Dyatlov winter trek.",
        }
        self.assertIsNone(
            media_engine_v2._normalize_dyatlov_historic_ski_equipment_scene(
                non_equipment_scene, "Incidente do Passo Dyatlov"
            )
        )

    def test_dyatlov_tent_normalization_uses_licensed_1958_ural_context(self):
        scene = {
            "query": "vintage torn canvas tent fabric in snow",
            "segment": "Eles fugiram para a neve sem sapatos após rasgarem",
        }
        result = media_engine_v2._normalize_dyatlov_tent_visual_query(
            scene,
            "ASSUNTO: Caso Dyatlov",
        )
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
        self.assertEqual(scene["era"], "January 1958")
        self.assertEqual(scene["visual_mode"], "human_context")
        self.assertEqual(
            result["reason"],
            "DYATLOV_TENT_HOOK_USES_ATTRIBUTED_JANUARY_1958_URAL_EXPEDITION_CONTEXT",
        )


class TargetedShipSuppliesSearchTests(unittest.TestCase):
    def test_historical_ship_provisions_get_specific_bounded_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "ship provisions barrels and supplies on wooden deck",
            [],
            scene_context="ASSUNTO: O desaparecimento da tripulação do navio Mary Celeste",
        )
        self.assertEqual(len(queries), 3)
        lowered = [query.casefold() for query in queries]
        self.assertIn(
            "o desaparecimento da tripulação do navio mary celeste sailing ship provisions barrels supplies on wooden deck",
            lowered,
        )
        self.assertIn(
            "nineteenth century sailing vessel deck with food provisions barrels and cargo",
            lowered,
        )
        self.assertIn(
            "historic merchant sailing ship interior stores provisions stacked barrels",
            lowered,
        )

    def test_unrelated_ship_scene_does_not_trigger_supplies_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "abandoned sailing ship at sea",
            [],
        )
        self.assertEqual(queries, [])


class TargetedManuscriptResearchSearchTests(unittest.TestCase):
    def test_named_voynich_research_scene_prioritizes_subject_specific_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "researcher looking at ancient document in academic archive",
            ["researcher", "document"],
            scene_context="ASSUNTO: Gerard Cheshire e o Manuscrito Voynich",
        )
        self.assertEqual(len(queries), 3)
        self.assertIn(
            "Gerard Cheshire e o Manuscrito Voynich Voynich manuscript researcher examining manuscript in archive",
            queries,
        )
        self.assertTrue(any("Voynich" in query for query in queries))
        self.assertTrue(any("handwritten pages" in query for query in queries))

    def test_generic_research_scene_does_not_trigger_voynich_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "researcher looking at ancient document in academic archive",
            ["researcher", "document"],
        )
        self.assertFalse(any("Voynich" in query for query in queries))


class TargetedWomanShadowSearchTests(unittest.TestCase):
    def test_distressed_woman_shadow_scene_prioritizes_low_light_photographs(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "distressed young woman sitting alone room shadow",
            ["woman", "shadow"],
            avoid=["happy", "party", "bright lighting"],
        )
        self.assertEqual(len(queries), 3)
        self.assertEqual(
            queries[0],
            "archival photograph of woman sitting alone in a dim room with deep shadows",
        )
        self.assertIn("shadowed interior", queries[1])
        self.assertIn("low light", queries[2])

    def test_ordinary_woman_portrait_does_not_trigger_shadow_scene_queries(self):
        queries = media_engine_v2._targeted_visual_search_queries(
            "woman portrait outdoors in daylight",
            ["woman"],
        )
        self.assertFalse(any("shadowed interior" in query for query in queries))


if __name__=="__main__": unittest.main()




class VisualSceneIntentNormalizationTests(unittest.TestCase):
    def test_ship_scene_uses_observable_composition_not_unverifiable_narrative(self):
        intent = media_engine_v2._visual_scene_intent(
            "abandoned sailing ship drifting in open ocean",
            ["ship"],
        )
        self.assertEqual(intent, "sailing ship on open ocean")

    def test_non_ship_scene_intent_is_preserved(self):
        intent = media_engine_v2._visual_scene_intent(
            "historic Russian town with wooden houses in snow",
            ["town", "snow"],
        )
        self.assertEqual(intent, "historic Russian town with wooden houses in snow")


class VisualRelevanceInflectionTests(unittest.TestCase):
    def test_must_inflection_does_not_count_as_independent_context(self):
        candidate = {"query_relevance": {"ok": False, "matched_terms": ["ski"]}}
        self.assertFalse(
            media_engine_v2._relaxed_relevance_acceptable(candidate, ["skiers"])
        )

    def test_independent_context_still_allows_relaxed_relevance(self):
        candidate = {"query_relevance": {"ok": False, "matched_terms": ["ski", "Soviet"]}}
        self.assertTrue(
            media_engine_v2._relaxed_relevance_acceptable(candidate, ["skiers"])
        )


class VisualAvoidNormalizationTests(unittest.TestCase):
    def test_vague_avoids_are_removed_but_concrete_exclusions_remain(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            routes = base / "roteiros"
            routes.mkdir()
            (routes / "scene_map_X.json").write_text(
                json.dumps({
                    "scenes": [{
                        "scene": 1,
                        "segment": "Mary Celeste ship near Haiti",
                        "query": "historic ship near Haitian coastline",
                        "must_have": [],
                        "avoid": ["wrong person", "unrelated event", "modern smartphone"],
                    }]
                }),
                encoding="utf-8",
            )
            with patch.object(media_engine_v2, "BASE", base):
                scenes = media_engine_v2.load_scene_map("X")

        self.assertEqual(scenes[0]["avoid"], ["modern smartphone"])
