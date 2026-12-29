#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cc0_sfx_library import load_library, resolve_events
from creative_style_profiles import build_scene_overlay
from kokoro_tts_adapter import PT_BR_VOICES
from map_scene_overlay import (
    render_country_map,
    _country_from_scene,
    _write_png,
    _project,
    HEIGHT,
    WIDTH,
)
import optional_visual_processors
from optional_visual_processors import process_image_for_render
import recorded_voice_adapter
from tools import import_cc0_sfx, install_optional_processors, install_visual_assets
from tools.render_lucide_icons import ICONS, render_all
from tools.install_visual_assets import FONTS
from render_v2.ffmpeg_visual_renderer import _color_lut_filter, _fontfile_filter


ROOT = Path(__file__).resolve().parents[1]


class VisualMediaAssetTests(unittest.TestCase):
    def test_cinematic_cube_is_small_and_well_formed(self):
        path = ROOT / "assets" / "luts" / "cinematic_soft.cube"
        self.assertLess(path.stat().st_size, 32 * 1024)
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            value = line.strip()
            if not value or value.startswith("#") or value.startswith("TITLE"):
                continue
            if value.startswith(("LUT_3D_SIZE", "DOMAIN_MIN", "DOMAIN_MAX")):
                continue
            parts = value.split()
            self.assertEqual(len(parts), 3)
            rgb = [float(part) for part in parts]
            self.assertTrue(all(0.0 <= channel <= 1.0 for channel in rgb))
            rows.append(rgb)
        self.assertEqual(len(rows), 9 ** 3)

    def test_ffmpeg_resolves_lut_from_configured_file(self):
        lut = ROOT / "assets" / "luts" / "cinematic_soft.cube"
        with patch.dict(os.environ, {"SAP_COLOR_LUT": str(lut)}):
            expression = _color_lut_filter()
        self.assertIn("lut3d=file=", expression)
        self.assertIn("cinematic_soft.cube", expression)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for LUT smoke test")
    def test_cinematic_lut_compiles_in_ffmpeg(self):
        lut = ROOT / "assets" / "luts" / "cinematic_soft.cube"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "lut-smoke.png"
            result = subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=red:s=64x64:r=1:d=1",
                    "-vf", f"lut3d=file='{lut}':interp=tetrahedral",
                    "-frames:v", "1", str(output),
                ],
                capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 80)

    def test_font_resolution_prefers_montserrat_or_poppins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            montserrat = root / "Montserrat[wght].ttf"
            poppins = root / "Poppins[wght].ttf"
            montserrat.write_bytes(b"fake-montserrat-font")
            poppins.write_bytes(b"fake-poppins-font")
            with patch.dict(os.environ, {
                "SAP_STUDIO_FONT": "Poppins",
                "SAP_FONT_FILE": str(poppins),
            }):
                expression = _fontfile_filter()
            self.assertIn("Poppins", expression)

    def test_google_fonts_install_manifest_uses_existing_distribution_files(self):
        self.assertIn("Montserrat[wght].ttf", FONTS)
        self.assertIn("Poppins-Regular.ttf", FONTS)
        self.assertIn("Poppins-Bold.ttf", FONTS)
        self.assertNotIn("Poppins[wght].ttf", FONTS)
        self.assertTrue(all(len(value) == 3 for value in FONTS.values()))

    def test_ffmpeg_font_resolver_honors_custom_install_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            font = root / "Montserrat[wght].ttf"
            font.write_bytes(b"test-font-placeholder")
            with patch.dict(os.environ, {
                "SAP_STUDIO_FONT": "Montserrat",
                "SAP_FONT_INSTALL_DIR": str(root),
                "SAP_FONT_FILE": "",
            }):
                expression = _fontfile_filter()
            escaped_font = str(font).replace("[", r"\[").replace("]", r"\]")
            self.assertIn(escaped_font, expression)

    def test_vox_callouts_map_roles_to_lucide_and_twemoji(self):
        cases = [
            ("evidence", "document", "search", "1f50d"),
            ("reveal", "environment", "lightbulb", "1f4a1"),
            ("hook", "environment", "zap", "26a1"),
            ("development", "map_context", "map-pin", "1f4cd"),
        ]
        for role, mode, icon, emoji in cases:
            with self.subTest(role=role, mode=mode):
                result = build_scene_overlay(
                    "vox_explainer",
                    "Esta cena apresenta um fato documentado.",
                    2,
                    narrative_role=role,
                    visual_mode=mode,
                )
                self.assertEqual(result["callout"]["icon"], icon)
                self.assertEqual(result["callout"]["twemoji_code"], emoji)

    def test_map_country_matching_requires_a_grounded_country_or_city(self):
        feature = {
            "type": "Feature",
            "properties": {"ADMIN": "Brazil", "NAME": "Brazil"},
            "geometry": {"type": "Polygon", "coordinates": []},
        }
        self.assertIs(_country_from_scene({"segment": "História em Imperatriz"}, [feature]), feature)
        self.assertIsNone(_country_from_scene({"segment": "A invenção da máquina"}, [feature]))

    def test_natural_earth_map_is_cached_per_country_and_dataset(self):
        feature = {
            "type": "Feature",
            "properties": {"ADMIN": "Brazil", "NAME": "Brazil", "LABEL_X": -52.0, "LABEL_Y": -10.0},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[-74, -34], [-34, -34], [-34, 5], [-74, 5], [-74, -34]]],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            output_a = base / "renders" / "map_a.png"
            output_b = base / "renders" / "map_b.png"
            geo_cache = base / "cache" / "natural-earth" / "ne_110m_admin_0_countries.geojson"
            geo_cache.parent.mkdir(parents=True)
            geo_cache.write_text('{"features":[]}', encoding="utf-8")
            with patch("map_scene_overlay._fetch_geojson", return_value={"features": [feature]}), \
                 patch("map_scene_overlay._fill_ring", wraps=__import__("map_scene_overlay")._fill_ring) as fill:
                first = render_country_map({"segment": "História do Brasil"}, output_a, base_dir=base)
                fill_count_after_first = fill.call_count
                second = render_country_map({"segment": "História do Brasil"}, output_b, base_dir=base)
            self.assertEqual(first["country"], "Brazil")
            self.assertFalse(first["render_cache_hit"])
            self.assertTrue(second["render_cache_hit"])
            self.assertGreater(fill_count_after_first, 0)
            self.assertEqual(fill.call_count, fill_count_after_first)
            self.assertEqual(output_a.read_bytes(), output_b.read_bytes())

    def test_map_png_writer_creates_small_valid_rgb_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.png"
            pixels = bytearray([12, 24, 36] * (WIDTH * HEIGHT))
            _write_png(path, pixels)
            data = path.read_bytes()
            self.assertTrue(data.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))), msg=f"Invalid PNG header: {path.name}")
            width, height = struct.unpack(">II", data[16:24])
            self.assertEqual((width, height), (WIDTH, HEIGHT))
            self.assertLess(path.stat().st_size, 100_000)

    def test_map_projection_bounds_longitude_and_latitude(self):
        x, y = _project([240.0, 91.0])
        self.assertGreaterEqual(x, 12)
        self.assertLessEqual(x, WIDTH - 12)
        self.assertGreaterEqual(y, 10)
        self.assertLessEqual(y, HEIGHT - 10)

    def test_cc0_library_accepts_valid_hash_and_rejects_other_licences(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "assets" / "sfx"
            root.mkdir(parents=True)
            good = root / "hit.wav"
            good.write_bytes(b"fake-audio-data" * 150)
            bad = root / "attribution.wav"
            bad.write_bytes(b"fake-audio-data" * 150)
            data = {
                "sounds": [
                    {
                        "type": "hit_soft", "file": "hit.wav", "license": "CC0-1.0",
                        "sha256": hashlib.sha256(good.read_bytes()).hexdigest(),
                        "creator": "Test", "source_url": "https://freesound.org/people/test/sounds/1/",
                    },
                    {
                        "type": "riser_hit", "file": "attribution.wav", "license": "CC-BY-4.0",
                        "sha256": hashlib.sha256(bad.read_bytes()).hexdigest(),
                    },
                ]
            }
            (root / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
            library, issues = load_library(base)
            self.assertIn("hit_soft", library)
            self.assertTrue(any("not_cc0" in item for item in issues))
            self.assertNotIn("riser_hit", library)

    def test_cc0_sfx_events_follow_timeline_scene_order_and_safe_gain(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "assets" / "sfx"
            roteiro = base / "roteiros"
            root.mkdir(parents=True)
            roteiro.mkdir(parents=True)
            sound = root / "tick.wav"
            sound.write_bytes(b"test-audio" * 200)
            (root / "manifest.json").write_text(json.dumps({
                "sounds": [{
                    "type": "subtle_tick", "file": "tick.wav",
                    "license": "CC0-1.0",
                    "sha256": hashlib.sha256(sound.read_bytes()).hexdigest(),
                    "creator": "Test", "source_url": "https://freesound.org/people/test/sounds/2/",
                }]
            }), encoding="utf-8")
            (roteiro / "sound_design_demo.json").write_text(json.dumps({
                "events": [{"scene": 2, "type": "subtle_tick", "max_duration": 0.7, "gain_db": 12}]
            }), encoding="utf-8")
            timeline = {
                "scenes": [
                    {"scene_id": "opening", "start_time": 0.0},
                    {"scene_id": "second", "start_time": 3.25},
                ]
            }
            events, issues = resolve_events(base, "demo", timeline)
            self.assertFalse(issues)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["scene_number"], 2)
            self.assertAlmostEqual(events[0]["offset_seconds"], 3.31)
            self.assertEqual(events[0]["gain_db"], -10.0)

    def test_optional_image_processors_are_noop_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "original.jpg"
            source.write_bytes(b"source-image")
            with patch.dict(os.environ, {"SAP_REMBG": "0", "SAP_REALESRGAN": "0"}):
                result = process_image_for_render(
                    source, Path(tmp) / "derived",
                    creative_style="paper",
                    scene={"visual_mode": "human_context", "shot_type": "portrait"},
                )
            self.assertFalse(result["derived"])
            self.assertEqual(result["path"], source)
            self.assertFalse((Path(tmp) / "derived").exists())

    def test_lucide_fallback_icons_are_small_valid_pngs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(render_all(root), len(ICONS))
            for name in ICONS:
                path = root / f"{name}.png"
                data = path.read_bytes()
                self.assertTrue(data.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))), msg=f"Invalid PNG header: {path.name}")
                width, height = struct.unpack(">II", data[16:24])
                self.assertEqual((width, height), (64, 64))
                self.assertLess(path.stat().st_size, 8_000)
            self.assertTrue((root / "ATTRIBUTION.txt").is_file())

    def test_rembg_reuses_the_model_session_across_scene_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_a = root / "portrait_a.jpg"
            source_b = root / "portrait_b.jpg"
            source_a.write_bytes(b"image-a")
            source_b.write_bytes(b"image-b")
            fake_session = object()
            fake_rembg = SimpleNamespace(
                new_session=Mock(return_value=fake_session),
                remove=Mock(return_value=b"rgba-output" * 40),
            )
            optional_visual_processors._REMBG_SESSIONS.clear()
            try:
                with patch.dict(sys.modules, {"rembg": fake_rembg}), \
                     patch.object(optional_visual_processors, "available_ram_mb", return_value=4096), \
                     patch.dict(os.environ, {"SAP_REMBG": "1", "SAP_REALESRGAN": "0", "SAP_REMBG_MODEL": "u2netp"}):
                    result_a = process_image_for_render(
                        source_a, root / "derived", creative_style="vox_explainer",
                        scene={"visual_mode": "human_context"},
                    )
                    result_b = process_image_for_render(
                        source_b, root / "derived", creative_style="paper",
                        scene={"visual_mode": "object"},
                    )
                self.assertTrue(result_a["cutout"])
                self.assertTrue(result_b["cutout"])
                self.assertEqual(fake_rembg.new_session.call_count, 1)
                self.assertEqual(fake_rembg.remove.call_count, 2)
            finally:
                optional_visual_processors._REMBG_SESSIONS.clear()

    def test_deepfilter_preprocesses_recorded_voice_as_48khz_mono_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "narration.mp3"
            source.write_bytes(b"recorded-audio" * 200)
            calls = []

            def fake_run_group(command, **kwargs):
                calls.append(command)
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"wav-data" * 100)
                elif command[0] == "/usr/bin/deepFilter":
                    out_dir = Path(command[command.index("--output-dir") + 1])
                    (out_dir / "deepfilter_input_48k.wav").write_bytes(b"clean-wav" * 100)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch.object(recorded_voice_adapter.shutil, "which", return_value="/usr/bin/deepFilter"), \
                 patch.object(recorded_voice_adapter, "run_group", side_effect=fake_run_group), \
                 patch.dict(os.environ, {"SAP_AUDIO_DENOISE": "deepfilternet"}):
                result = recorded_voice_adapter.render(source, root / "work")

            self.assertTrue(result.is_file())
            self.assertEqual(calls[0][0], "ffmpeg")
            self.assertIn("48000", calls[0])
            self.assertEqual(calls[0][calls[0].index("-ac") + 1], "1")
            self.assertEqual(calls[1][0], "/usr/bin/deepFilter")

    def test_optional_installer_kokoro_path_does_not_fail_on_missing_shutil_import(self):
        with patch.object(install_optional_processors.shutil, "which", return_value=None), \
             patch.object(install_optional_processors, "_pip") as pip_install, \
             patch.object(install_optional_processors.sys, "argv", ["install_optional_processors.py", "--kokoro"]):
            result = install_optional_processors.main()
        self.assertEqual(result, 0)
        pip_install.assert_called_once_with("kokoro>=0.9.2", "soundfile")

    def test_cc0_import_rejects_invalid_manifest_before_copying_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets" / "sfx"
            root.mkdir(parents=True)
            source = Path(tmp) / "effect.wav"
            source.write_bytes(b"audio-sample" * 250)
            (root / "manifest.json").write_text('{"sounds":"not-a-list"}', encoding="utf-8")
            argv = [
                "import_cc0_sfx.py", "--file", str(source), "--type", "hit_soft",
                "--source-url", "https://freesound.org/people/test/sounds/1/",
                "--creator", "Test Creator", "--license", "CC0-1.0",
            ]
            with patch.object(import_cc0_sfx, "ROOT", root), \
                 patch("sys.argv", argv):
                with self.assertRaises(SystemExit):
                    import_cc0_sfx.main()
            self.assertFalse((root / "hit_soft.wav").exists())

    def test_cc0_import_writes_atomic_manifest_with_creator_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets" / "sfx"
            root.mkdir(parents=True)
            source = Path(tmp) / "effect.wav"
            source.write_bytes(b"audio-sample" * 250)
            argv = [
                "import_cc0_sfx.py", "--file", str(source), "--type", "hit_soft",
                "--source-url", "https://freesound.org/people/test/sounds/1/",
                "--creator", "Test Creator", "--license", "CC0-1.0",
            ]
            with patch.object(import_cc0_sfx, "ROOT", root), \
                 patch("sys.argv", argv):
                self.assertEqual(import_cc0_sfx.main(), 0)
            data = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data["sounds"]), 1)
            self.assertEqual(data["sounds"][0]["creator"], "Test Creator")
            imported = root / data["sounds"][0]["file"]
            self.assertTrue(imported.is_file())
            self.assertEqual(data["sounds"][0]["sha256"], hashlib.sha256(imported.read_bytes()).hexdigest())

    def test_cc0_import_manifest_failure_does_not_replace_existing_sound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets" / "sfx"
            root.mkdir(parents=True)
            old_sound = root / "hit_soft_old.wav"
            old_sound.write_bytes(b"old-audio" * 200)
            old_hash = hashlib.sha256(old_sound.read_bytes()).hexdigest()
            (root / "manifest.json").write_text(json.dumps({
                "sounds": [{
                    "type": "hit_soft", "file": old_sound.name,
                    "license": "CC0-1.0", "sha256": old_hash,
                    "creator": "Old creator",
                    "source_url": "https://freesound.org/people/old/sounds/1/",
                }]
            }), encoding="utf-8")
            source = Path(tmp) / "new.wav"
            source.write_bytes(b"new-audio" * 250)
            argv = [
                "import_cc0_sfx.py", "--file", str(source), "--type", "hit_soft",
                "--source-url", "https://freesound.org/people/new/sounds/2/",
                "--creator", "New creator", "--license", "CC0-1.0",
            ]
            with (
                patch.object(import_cc0_sfx, "ROOT", root),
                patch("sys.argv", argv),
                patch.object(import_cc0_sfx, "_atomic_json", side_effect=OSError("disk full")),
            ):
                with self.assertRaises(OSError):
                    import_cc0_sfx.main()
            self.assertEqual(old_sound.read_bytes(), b"old-audio" * 200)
            self.assertEqual(sorted(p.name for p in root.glob("hit_soft_*.wav")), [old_sound.name])
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["sounds"][0]["file"], old_sound.name)

    def test_cc0_reimport_manifest_failure_preserves_same_existing_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets" / "sfx"
            root.mkdir(parents=True)
            source = Path(tmp) / "same.wav"
            payload = b"same-audio" * 250
            source.write_bytes(payload)
            source_sha = hashlib.sha256(payload).hexdigest()
            existing = root / f"hit_soft_{source_sha[:12]}.wav"
            existing.write_bytes(payload)
            manifest_before = {
                "schema": "shortautopro-sfx-library-v1",
                "sounds": [{
                    "type": "hit_soft", "file": existing.name,
                    "license": "CC0-1.0", "sha256": source_sha,
                    "creator": "Previous creator",
                    "source_url": "https://freesound.org/people/previous/sounds/3/",
                }],
            }
            (root / "manifest.json").write_text(json.dumps(manifest_before), encoding="utf-8")
            argv = [
                "import_cc0_sfx.py", "--file", str(source), "--type", "hit_soft",
                "--source-url", "https://freesound.org/people/current/sounds/4/",
                "--creator", "Current creator", "--license", "CC0-1.0",
            ]
            with (
                patch.object(import_cc0_sfx, "ROOT", root),
                patch("sys.argv", argv),
                patch.object(import_cc0_sfx, "_atomic_json", side_effect=OSError("disk full")),
            ):
                with self.assertRaises(OSError):
                    import_cc0_sfx.main()
            self.assertTrue(existing.is_file())
            self.assertEqual(existing.read_bytes(), payload)
            self.assertEqual(json.loads((root / "manifest.json").read_text(encoding="utf-8")), manifest_before)

    def test_visual_asset_font_cache_uses_argument_list_not_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            font = root / "TestFont.ttf"
            font.write_bytes(bytes.fromhex("00010000") + b"x" * 30000)
            (root / "TestFont-OFL.txt").write_text("SIL OFL", encoding="utf-8")
            with (
                patch.object(install_visual_assets, "FONT_DIR", root),
                patch.object(install_visual_assets, "FONTS", {
                    "TestFont.ttf": ("https://example.invalid/font.ttf",
                                     "https://example.invalid/OFL.txt",
                                     "TestFont-OFL.txt"),
                }),
                patch.object(install_visual_assets.shutil, "which", return_value="/usr/bin/fc-cache"),
                patch.object(install_visual_assets.subprocess, "run",
                             return_value=SimpleNamespace(returncode=0)) as run,
            ):
                self.assertEqual(install_visual_assets.install_fonts(), 1)
            run.assert_called_once_with(
                ["/usr/bin/fc-cache", "-f", str(root)],
                check=False,
                timeout=30,
            )

    def test_kokoro_exposes_the_supported_pt_br_voices(self):
        self.assertEqual(PT_BR_VOICES, {"pf_dora", "pm_alex", "pm_santa"})


if __name__ == "__main__":
    unittest.main()
