import unittest
from pathlib import Path

from media_provider_v2 import MediaProviderV2
from media_provider_router_v2 import _normalize_image_extension, _query_variants, _wikimedia_image_url


class MediaProviderV2Tests(unittest.TestCase):
    def test_image_extension_matches_downloaded_signature(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            root = Path(tmp)
            png = root / "scene_01_wikimedia.jpg"
            png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"fixture")
            normalized = _normalize_image_extension(png)
            self.assertEqual(normalized.suffix, ".png")
            self.assertTrue(normalized.is_file())
            self.assertFalse(png.exists())

            webp = root / "scene_02_wikimedia.jpg"
            webp.write_bytes(b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"fixture")
            normalized = _normalize_image_extension(webp)
            self.assertEqual(normalized.suffix, ".webp")
            self.assertTrue(normalized.is_file())

    def test_wikimedia_uses_large_thumbnail_when_available(self):
        info = {
            "thumburl": "https://example.test/thumb.jpg",
            "url": "https://example.test/original.jpg",
            "thumbwidth": 1920,
            "thumbheight": 1080,
            "width": 4000,
            "height": 3000,
        }
        self.assertEqual(_wikimedia_image_url(info), info["thumburl"])

    def test_wikimedia_falls_back_to_original_when_thumbnail_is_too_small(self):
        info = {
            "thumburl": "https://example.test/thumb.jpg",
            "url": "https://example.test/original.jpg",
            "thumbwidth": 640,
            "thumbheight": 480,
            "width": 2400,
            "height": 1600,
        }
        self.assertEqual(_wikimedia_image_url(info), info["url"])

    def test_wikimedia_keeps_available_url_when_resolution_is_unknown(self):
        info = {"thumburl": "https://example.test/thumb.jpg", "url": ""}
        self.assertEqual(_wikimedia_image_url(info), info["thumburl"])

    def test_unknown_download_signature_is_not_relabelled(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene_01_wikimedia.jpg"
            path.write_bytes(b"<html>rate limited</html>")
            normalized = _normalize_image_extension(path)
            self.assertEqual(normalized, path)
            self.assertTrue(path.is_file())

    def test_provider_boundary_is_small_and_explicit(self):
        self.assertEqual(
            {"search", "prepare", "download"},
            {
                name for name in ("search", "prepare", "download")
                if callable(getattr(MediaProviderV2, name, None))
            },
        )

    def test_provider_boundary_does_not_import_legacy(self):
        source = Path("media_provider_v2.py").read_text(encoding="utf-8")
        self.assertNotIn("from midia import", source)
        self.assertNotIn("import midia", source)

    def test_provider_boundary_does_not_own_rendering(self):
        source = Path("media_provider_v2.py").read_text(encoding="utf-8")
        self.assertNotIn("render_engine_v2", source)
        self.assertNotIn("ffmpeg", source.lower())
        self.assertNotIn("SHORT_ID", source)

    def test_maritime_must_uses_bounded_retrieval_aliases(self):
        variants = _query_variants(
            "abandoned wooden brigantine ship drifting in atlantic ocean",
            ["ship"],
        )
        self.assertLessEqual(len(variants), 8)
        self.assertIn("ship", variants)
        self.assertTrue(
            any(item in variants for item in ("vessel", "boat", "watercraft")),
            variants,
        )


    def test_darkness_alias_preserves_scene_context(self):
        variants = _query_variants(
            "dark snowy mountain slope at night winter storm",
            ["darkness"],
        )
        self.assertLessEqual(len(variants), 8)
        self.assertTrue(
            any(
                "snowy mountain slope" in item.casefold()
                and "nighttime" in item.casefold()
                for item in variants
            ),
            variants,
        )

    def test_night_water_search_keeps_expanding_after_metadata_match(self):
        from media_provider_router_v2 import MediaProviderRouterV2

        query = "dark eerie ocean horizon at night Bass Strait Australia"

        class RecordingProvider:
            def __init__(self):
                self.queries = []

            def search(self, variant, _must, _avoid):
                self.queries.append(variant)
                if len(self.queries) == 1:
                    return [{
                        "id": "first-catalog-hit",
                        "fonte": "Fixture",
                        "title": "Bass Strait dark ocean horizon at night",
                        "avoid_hits": 0,
                        "must_hits": 0,
                    }]
                return []

        provider = RecordingProvider()
        result = MediaProviderRouterV2(providers=[provider]).search(query, [], [])
        self.assertEqual(len(result), 1)
        self.assertEqual(len(provider.queries), len(_query_variants(query, [])))
        self.assertGreater(len(provider.queries), 1)

    def test_night_ocean_search_expands_context_without_relaxing_acceptance(self):
        query = "dark eerie ocean horizon at night Bass Strait Australia"
        variants = _query_variants(query, [])
        self.assertLessEqual(len(variants), 8)
        self.assertIn(query, variants)
        self.assertTrue(
            any(
                ("ocean" in item.casefold() or "sea" in item.casefold() or "water" in item.casefold())
                and ("night" in item.casefold() or "moonlit" in item.casefold())
                for item in variants
            ),
            variants,
        )
        self.assertTrue(any("Bass Strait" in item for item in variants), variants)

    def test_car_must_uses_bounded_vehicle_retrieval_aliases(self):
        variants = _query_variants(
            "archival photograph of a car on a city street",
            ["car"],
        )
        self.assertLessEqual(len(variants), 8)
        self.assertIn("car", variants)
        self.assertTrue(
            any(item in variants for item in ("automobile", "motor vehicle", "road vehicle")),
            variants,
        )

    def test_retrieval_aliases_do_not_weaken_strict_acceptance(self):
        provider = MediaProviderV2(router=object())
        candidate = {
            "id": "metadata-does-not-prove-ship",
            "fonte": "Mock",
            "must_hits": 0,
            "avoid_hits": 0,
            "score": 100,
            "descricao": "A vessel at sea",
        }
        self.assertEqual(provider.prepare([candidate], 1), [])

    def test_query_relevance_ignores_generic_wikimedia_categories(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "Portrait of Lord Buddha created with money in Kahtein festival",
            "image_description": "Portrait created from money",
            "tags": ["Category:Money", "Category:Portraits"],
            "descricao": "Category:Money Category:Portraits",
        }
        result = query_relevance("bundle of twenty dollar bills ransom money", candidate)
        self.assertFalse(result["ok"])
        self.assertEqual(result["matched_terms"], ["money"])

    def test_query_relevance_ignores_wikimedia_file_namespace_and_casebook_title(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "File:Conan Doyle - The Case book of Sherlock Holmes, 1927.djvu",
            "image_description": (
                "File:Conan Doyle - The Case book of Sherlock Holmes. "
                "Books from the United States; DjVu files in English; "
                "Files by User:Cunegonde1/Books; scans from HathiTrust."
            ),
        }
        result = query_relevance(
            "detectives examining old case files on desk", candidate
        )
        self.assertFalse(result["ok"], result)
        self.assertNotIn("case", result["matched_terms"])

    def test_query_relevance_disambiguates_classified_ad_from_classified_documents(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "File:Frantisek Dolejska classified ad 1869.jpg",
            "image_description": (
                "Classified ad promoting stenography classes; classified advertising "
                "in newspapers of the Kingdom of Bohemia."
            ),
        }
        result = query_relevance(
            "old classified government documents in folder", candidate
        )
        self.assertFalse(result["ok"], result)
        self.assertNotIn("classified", result["matched_terms"])

    def test_query_relevance_accepts_specific_title_and_description_match(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "Vintage Boeing 727 on airport tarmac",
            "image_description": "Vintage Boeing 727 parked on airport tarmac",
            "tags": ["Category:Airplanes"],
        }
        result = query_relevance("vintage Boeing 727 on airport tarmac", candidate)
        self.assertTrue(result["ok"], result)
        self.assertGreaterEqual(result["ratio"], 0.6)

    def test_query_relevance_accepts_relevant_partial_title_for_long_scene_query(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "Pine forest in winter after snowfall",
            "image_description": "Snow-covered conifer forest",
            "tags": ["Category:Forests"],
        }
        result = query_relevance(
            "frigid Ural mountains forest winter snowstorm", candidate
        )
        self.assertTrue(result["ok"], result)
        self.assertGreaterEqual(result["matched_count"], 2)

    def test_wikimedia_rejects_unknown_restricted_and_disputed_licenses(self):
        import media_provider_router_v2 as router
        for name in (
            "",
            "CC BY-NC 4.0",
            "CC BY-ND 4.0",
            "PD-RU-exempt",
            "PD RU exempt",
            "Copyrighted, all rights reserved",
        ):
            self.assertFalse(router._wikimedia_license_is_reusable(name), name)
        for name in ("Public domain", "CC BY 4.0", "CC BY-SA 2.0", "CC0"):
            self.assertTrue(router._wikimedia_license_is_reusable(name), name)

    def test_wikimedia_object_name_supports_contextual_relevance_with_generic_filename(self):
        from unittest.mock import patch
        import media_provider_router_v2 as router

        query = "cryptographer analyzing ancient mysterious manuscript on desk"

        class Response:
            ok = True
            status_code = 200
            headers = {}

            def json(self):
                return {
                    "query": {
                        "pages": {
                            "123": {
                                "pageid": 123,
                                "title": "File:scan_001.jpg",
                                "imageinfo": [{
                                    "mime": "image/jpeg",
                                    "thumburl": "https://example.test/scan_001.jpg",
                                    "url": "https://example.test/original_001.jpg",
                                    "thumbwidth": 1920,
                                    "thumbheight": 1080,
                                    "width": 3000,
                                    "height": 2000,
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:scan_001.jpg",
                                    "extmetadata": {
                                        "ObjectName": {"value": "Ancient manuscript on desk"},
                                        "ImageDescription": {"value": ""},
                                        "Artist": {"value": "Example Creator"},
                                        "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                                    },
                                }],
                                "categories": [
                                    {"title": "Category:Manuscripts"},
                                ],
                            }
                        }
                    }
                }

        with patch.object(router, "provider_gate", return_value=(True, "", 0)), \
             patch.object(router.requests, "get", return_value=Response()), \
             patch.object(router, "note_response", return_value="SUCCESS"), \
             patch.object(router, "note_provider_event"), \
             patch.object(router, "_WIKIMEDIA_CACHE", {}):
            candidates = router.WikimediaProvider().search(
                query,
                ["manuscript"],
                [],
            )

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["object_name"], "Ancient manuscript on desk")
        self.assertEqual(candidates[0]["license"], "CC BY-SA 4.0")
        self.assertEqual(candidates[0]["credit_author"], "Example Creator")
        self.assertEqual(candidates[0]["credit_page"], "https://commons.wikimedia.org/wiki/File:scan_001.jpg")
        relevance = router.query_relevance(query, candidates[0])
        self.assertTrue(relevance["ok"], relevance)
        self.assertIn("ancient", relevance["matched_terms"])
        self.assertIn("manuscript", relevance["matched_terms"])
        self.assertIn("desk", relevance["matched_terms"])

    def test_portuguese_manuscript_query_adds_english_commons_retrieval(self):
        query = "Manuscrito Voynich investigation documents archive documentary photography"
        variants = _query_variants(query, [])
        self.assertLessEqual(len(variants), 8)
        self.assertIn("Voynich manuscript", variants)
        self.assertIn("Category:Voynich manuscript", variants)
        self.assertTrue(
            any(
                "manuscript" in item.casefold() and "voynich" in item.casefold()
                for item in variants
            ),
            variants,
        )

    def test_wikimedia_reads_voynich_category_members_with_licensed_metadata(self):
        from unittest.mock import patch
        import media_provider_router_v2 as router

        class Response:
            ok = True
            status_code = 200
            headers = {}

            def json(self):
                return {
                    "query": {
                        "pages": {
                            "123": {
                                "pageid": 123,
                                "title": "File:Voynich Manuscript (149).jpg",
                                "imageinfo": [{
                                    "mime": "image/jpeg",
                                    "thumburl": "https://example.test/voynich149.jpg",
                                    "url": "https://example.test/voynich149-original.jpg",
                                    "thumbwidth": 1158,
                                    "thumbheight": 1536,
                                    "width": 1158,
                                    "height": 1536,
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Voynich_Manuscript_(149).jpg",
                                    "extmetadata": {
                                        "ObjectName": {"value": "Voynich Manuscript (149)"},
                                        "ImageDescription": {"value": "A page from the Voynich manuscript"},
                                        "Artist": {"value": "Unknown"},
                                        "LicenseShortName": {"value": "Public domain"},
                                        "LicenseUrl": {"value": ""},
                                    },
                                }],
                                "categories": [
                                    {"title": "Category:Voynich manuscript"},
                                ],
                            }
                        }
                    }
                }

        with patch.object(router, "provider_gate", return_value=(True, "", 0)),              patch.object(router.requests, "get", return_value=Response()) as get,              patch.object(router, "note_response", return_value="SUCCESS"),              patch.object(router, "note_provider_event"),              patch.object(router, "_WIKIMEDIA_CACHE", {}):
            candidates = router.WikimediaProvider().search(
                "Category:Voynich manuscript", [], []
            )

        self.assertEqual(len(candidates), 1)
        self.assertIn("Voynich Manuscript (149)", candidates[0]["title"])
        self.assertEqual(candidates[0]["license"], "Public domain")
        self.assertEqual(candidates[0]["credit_page"],
            "https://commons.wikimedia.org/wiki/File:Voynich_Manuscript_(149).jpg")
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["generator"], "categorymembers")
        self.assertEqual(params["gcmtitle"], "Category:Voynich manuscript")
        self.assertEqual(params["gcmtype"], "file")

    def test_query_relevance_maps_portuguese_manuscript_to_catalog_term(self):
        from media_provider_router_v2 import query_relevance

        query = "Voynich documentary context manuscrito nunca comprovadamente archive"
        candidate = {
            "title": "Voynich manuscript folios from the Beinecke library",
            "image_description": "Illustrated pages from the Voynich manuscript",
        }
        result = query_relevance(query, candidate)
        self.assertTrue(result["ok"], result)
        self.assertIn("voynich", result["matched_terms"])
        self.assertIn("manuscript", result["matched_terms"])
        self.assertEqual(result["required_terms"], 2)

    def test_portuguese_manuscript_alias_does_not_accept_only_subject_overlap(self):
        from media_provider_router_v2 import query_relevance

        result = query_relevance(
            "Voynich documentary context manuscrito nunca comprovadamente archive",
            {"title": "Voynich astronomy lecture", "image_description": "Modern lecture hall"},
        )
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["matched_count"], 1)

    def test_query_relevance_accepts_one_overlap_for_short_scene_prompt(self):
        from media_provider_router_v2 import query_relevance

        result = query_relevance(
            "mysterious old ocean voyage atmosphere",
            {"title": "Ocean liner at sea", "description": "Historic vessel"},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["matched_terms"], ["ocean"])
        self.assertEqual(result["required_terms"], 1)

    def test_query_relevance_still_rejects_single_generic_overlap(self):
        from media_provider_router_v2 import query_relevance

        candidate = {
            "title": "Portrait of money at a festival",
            "image_description": "Portrait created from money",
            "tags": ["Category:Money", "Category:Portraits"],
        }
        result = query_relevance(
            "bundle of twenty dollar bills ransom money", candidate
        )
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["matched_count"], 1)

    def test_prepare_rejects_irrelevant_asset_even_when_must_hits(self):
        provider = MediaProviderV2(router=object())
        candidate = {
            "id": "generic-money-image", "fonte": "Wikimedia",
            "must_hits": 1, "avoid_hits": 0, "score": 100,
            "query_relevance": {
                "ok": False, "matched_terms": ["money"],
                "matched_count": 1, "query_term_count": 6,
                "required_terms": 4, "ratio": 0.167,
            },
        }
        self.assertEqual(provider.prepare([candidate], 1), [])

    def test_prepare_prefers_strict_must_verification(self):
        provider = MediaProviderV2(router=object())
        candidates = [
            {"id": "strict", "fonte": "Mock", "must_hits": 2, "avoid_hits": 0, "score": 50},
            {"id": "partial", "fonte": "Mock", "must_hits": 1, "avoid_hits": 0, "score": 90},
        ]
        result = provider.prepare(candidates, 2)
        self.assertEqual([x["id"] for x in result], ["strict"])

    def test_prepare_fails_closed_when_strict_must_is_empty(self):
        provider = MediaProviderV2(router=object())
        candidates = [
            {"id": "weak", "fonte": "Mock", "must_hits": 1, "avoid_hits": 0, "score": 30},
            {"id": "good", "fonte": "Mock", "must_hits": 1, "avoid_hits": 0, "score": 60},
            {"id": "wrong", "fonte": "Mock", "must_hits": 0, "avoid_hits": 0, "score": 100},
            {"id": "unsafe", "fonte": "Mock", "must_hits": 2, "avoid_hits": 1, "score": 100},
        ]
        self.assertEqual(provider.prepare(candidates, 2), [])


    def test_pilot_search_variants_add_cockpit_context_without_relaxing_relevance(self):
        query = "pilot screaming inside cockpit headset"
        variants = _query_variants(query, ["pilot"])
        self.assertLessEqual(len(variants), 8)
        self.assertEqual(variants[0], query)
        self.assertIn("pilot in cockpit headset", variants)
        self.assertIn("aircraft cockpit pilot", variants)

        from media_provider_router_v2 import query_relevance

        contextual = query_relevance(
            query,
            {"title": "Pilot in cockpit wearing a radio headset"},
        )
        generic = query_relevance(query, {"title": "Portrait of a pilot"})
        self.assertTrue(contextual["ok"], contextual)
        self.assertFalse(generic["ok"], generic)
    def test_microphone_search_variants_preserve_aviation_context(self):
        query = "vintage aviation radio microphone and control panel"
        variants = _query_variants(query, ["microphone"])
        self.assertLessEqual(len(variants), 8)
        self.assertEqual(variants[0], query)
        self.assertIn(
            "vintage aviation radio communication microphone and control panel",
            variants,
        )
        self.assertIn("pilot microphone", variants)
        self.assertIn("aircraft microphone", variants)


    def test_wikimedia_pdf_uses_only_a_sufficient_raster_thumbnail(self):
        info = {
            "mime": "application/pdf",
            "thumbmime": "image/jpeg",
            "thumburl": "https://upload.wikimedia.org/example/report.pdf/page1-960px-report.jpg",
            "url": "https://upload.wikimedia.org/example/report.pdf",
            "thumbwidth": 960,
            "thumbheight": 1242,
            "width": 1275,
            "height": 1650,
        }
        self.assertEqual(_wikimedia_image_url(info), info["thumburl"])

        missing_preview = dict(info, thumburl="", thumbmime="", thumbwidth=0, thumbheight=0)
        self.assertEqual(_wikimedia_image_url(missing_preview), "")

        undersized_preview = dict(info, thumbwidth=120, thumbheight=160)
        self.assertEqual(_wikimedia_image_url(undersized_preview), "")

    def test_wikimedia_search_keeps_pdf_only_when_raster_preview_exists(self):
        from unittest.mock import patch
        import media_provider_router_v2 as router

        query = "Autopsy Report of Elisa Lam"

        class Response:
            ok = True
            status_code = 200
            headers = {}

            def json(self):
                common = {
                    "mime": "application/pdf",
                    "thumbmime": "image/jpeg",
                    "thumburl": "https://upload.wikimedia.org/example/report.pdf/page1-960px-report.jpg",
                    "url": "https://upload.wikimedia.org/example/report.pdf",
                    "thumbwidth": 960,
                    "thumbheight": 1242,
                    "width": 1275,
                    "height": 1650,
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Autopsy_Report_of_Elisa_Lam.pdf",
                    "extmetadata": {
                        "ObjectName": {"value": "Autopsy Report of Elisa Lam"},
                        "ImageDescription": {"value": "County of Los Angeles Coroner autopsy report, dated 21 February 2013."},
                        "Artist": {"value": "County of Los Angeles Coroner's Office"},
                        "LicenseShortName": {"value": "Public Domain"},
                        "LicenseUrl": {"value": ""},
                    },
                }
                no_preview = dict(
                    common,
                    thumburl="",
                    thumbmime="",
                    thumbwidth=0,
                    thumbheight=0,
                )
                return {
                    "query": {
                        "pages": {
                            "123": {
                                "pageid": 123,
                                "title": "File:Autopsy Report of Elisa Lam.pdf",
                                "imageinfo": [common],
                                "categories": [{"title": "Category:Elisa Lam"}],
                            },
                            "456": {
                                "pageid": 456,
                                "title": "File:Unrelated Report.pdf",
                                "imageinfo": [no_preview],
                                "categories": [],
                            },
                        }
                    }
                }

        with patch.object(router, "provider_gate", return_value=(True, "", 0)), \
             patch.object(router.requests, "get", return_value=Response()), \
             patch.object(router, "note_response", return_value="SUCCESS"), \
             patch.object(router, "note_provider_event"), \
             patch.object(router, "_WIKIMEDIA_CACHE", {}):
            candidates = router.WikimediaProvider().search(query, ["document"], [])

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["url"], "https://upload.wikimedia.org/example/report.pdf/page1-960px-report.jpg")
        self.assertEqual(candidates[0]["source_file_mime"], "application/pdf")
        self.assertEqual(candidates[0]["preview_mime"], "image/jpeg")
        self.assertTrue(candidates[0]["is_document_preview"])

    def test_wikimedia_exact_file_query_uses_title_lookup_not_search(self):
        from unittest.mock import patch
        import media_provider_router_v2 as router

        class Response:
            ok = True
            status_code = 200
            headers = {}

            def json(self):
                return {"query": {"pages": {"-1": {"ns": 6, "title": "File:Example.jpg"}}}}

        with patch.object(router, "provider_gate", return_value=(True, "", 0)), patch.object(router.requests, "get", return_value=Response()) as get, patch.object(router, "note_response", return_value="SUCCESS"), patch.object(router, "note_provider_event"), patch.object(router, "_WIKIMEDIA_CACHE", {}):
            router.WikimediaProvider().search("File:Example.jpg", [], [])

        params = get.call_args.kwargs["params"]
        self.assertEqual(params.get("titles"), "File:Example.jpg")
        self.assertNotIn("generator", params)
        self.assertNotIn("gsrsearch", params)

if __name__ == "__main__":
    unittest.main()
