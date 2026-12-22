#!/usr/bin/env python3
"""Build the deterministic V2 edit plan from the validated motion plan.

Media acquisition and motion selection stay in their owning stages. This
boundary preserves the exact per-scene motion decisions instead of replacing
them with one generic zoom/pan for every scene.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", Path.home() / "ShortAutoPro")).resolve()
ALLOWED_MEDIA_TYPES = {"photo", "video"}
ALLOWED_PANS = {"left", "right", "center", "none"}


def atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        tmp = ""
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def validate_short_id(value: Any) -> str:
    sid = str(value or "").strip()
    if (
        not sid
        or len(sid) > 96
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", sid)
        or ".." in sid
    ):
        raise RuntimeError("RENDER_PLAN_INVALID:short_id")
    return sid


def read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}_missing") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}_unreadable") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}_root")
    return data


def finite_number(value: Any, label: str, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}")
    return max(low, min(high, number))


def _scene_number(scene: dict[str, Any], index: int, label: str) -> int:
    try:
        number = int(scene.get("scene", index))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}_scene_{index:02d}") from exc
    if number != index:
        raise RuntimeError(f"RENDER_PLAN_INVALID:{label}_numbering_{index:02d}")
    return number


def build_plan(sid: str, scene_map: dict[str, Any], motion_plan: dict[str, Any]) -> dict[str, Any]:
    if scene_map.get("short_id") not in (None, "", sid):
        raise RuntimeError("RENDER_PLAN_INVALID:scene_map_short_id")
    if motion_plan.get("short_id") not in (None, "", sid):
        raise RuntimeError("RENDER_PLAN_INVALID:motion_plan_short_id")

    scenes = scene_map.get("scenes")
    motion_scenes = motion_plan.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise RuntimeError("RENDER_PLAN_INVALID:scene_map")
    if not isinstance(motion_scenes, list) or len(motion_scenes) != len(scenes):
        raise RuntimeError("RENDER_PLAN_INVALID:motion_plan_scene_count")

    planned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, (scene, motion) in enumerate(zip(scenes, motion_scenes), 1):
        if not isinstance(scene, dict):
            raise RuntimeError(f"RENDER_PLAN_INVALID:scene_{index:02d}")
        if not isinstance(motion, dict):
            raise RuntimeError(f"RENDER_PLAN_INVALID:motion_scene_{index:02d}")
        _scene_number(motion, index, "motion_plan")

        scene_id = str(scene.get("scene_id", scene.get("scene", index))).strip()
        if not scene_id or scene_id in seen_ids:
            raise RuntimeError(f"RENDER_PLAN_INVALID:scene_id_{index:02d}")
        seen_ids.add(scene_id)

        media_type = str(motion.get("media_type", "")).strip().lower()
        if media_type not in ALLOWED_MEDIA_TYPES:
            raise RuntimeError(f"RENDER_PLAN_INVALID:media_type_scene_{index:02d}")

        pan = str(motion.get("pan", "center")).strip().lower()
        if pan not in ALLOWED_PANS:
            raise RuntimeError(f"RENDER_PLAN_INVALID:pan_scene_{index:02d}")

        zoom_start = finite_number(
            motion.get("zoom_start", 1.0),
            f"zoom_start_scene_{index:02d}",
            1.0,
            1.10,
        )
        zoom_end = finite_number(
            motion.get("zoom_end", zoom_start),
            f"zoom_end_scene_{index:02d}",
            zoom_start,
            1.10,
        )
        # Moving footage keeps its native camera movement. Still images retain
        # only the motion explicitly chosen by Motion Director.
        if media_type == "video":
            zoom_start = zoom_end = 1.0
            pan = "none"

        pace = finite_number(
            scene.get("pace_multiplier", 1.0),
            f"pace_scene_{index:02d}",
            0.78,
            1.14,
        )
        intensity = motion.get("intensity", 0)
        try:
            intensity = max(0, min(4, int(intensity)))
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError(f"RENDER_PLAN_INVALID:intensity_scene_{index:02d}")

        planned.append({
            "scene_id": scene_id,
            "pace_multiplier": pace,
            "media_type": media_type,
            "visual_mode": str(motion.get("visual_mode", scene.get("visual_mode", "environment"))),
            "shot_type": str(motion.get("shot_type", scene.get("shot_type", "medium"))),
            "narrative_role": str(motion.get("narrative_role", scene.get("narrative_role", "development"))),
            "motion_profile": str(motion.get("motion_profile", "still")),
            "motion_intensity": intensity,
            "zoom_start": zoom_start,
            "zoom_end": zoom_end,
            "pan": pan,
            # Render Engine V2's FFmpeg backend currently performs hard cuts.
            # Do not advertise a crossfade that the backend does not render.
            "cut_style": "editorial_cut",
            "transition_duration": 0.0,
        })

    return {
        "schema_version": "render-plan-v2",
        "short_id": sid,
        "motion_source_version": str(motion_plan.get("version", "")),
        "scene_count": len(planned),
        "scenes": planned,
    }


def main(short_id: str | None = None) -> int:
    import argparse

    if short_id is None:
        parser = argparse.ArgumentParser()
        parser.add_argument("--short-id", required=True)
        short_id = parser.parse_args().short_id

    try:
        sid = validate_short_id(short_id)
        source = BASE / "roteiros"
        scene_map = read_json(source / f"scene_map_{sid}.json", "scene_map")
    except Exception as exc:
        print(f"ERRO RENDER PLAN V2: {exc}")
        return 1

    # Scene identity is a hard invariant. Check it before loading the motion
    # plan so duplicate IDs can never be masked by a secondary missing artifact.
    scenes = scene_map.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        print("ERRO RENDER PLAN V2: RENDER_PLAN_INVALID:scene_map")
        return 1
    seen_ids: set[str] = set()
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise RuntimeError(f"RENDER_PLAN_INVALID:scene_{index:02d}")
        scene_id = str(scene.get("scene_id", scene.get("scene", index))).strip()
        if not scene_id or scene_id in seen_ids:
            raise RuntimeError(f"RENDER_PLAN_INVALID:scene_id_{index:02d}")
        seen_ids.add(scene_id)

    try:
        motion_plan = read_json(source / f"motion_plan_{sid}.json", "motion_plan")
        plan = build_plan(sid, scene_map, motion_plan)
        atomic(source / f"pro_edit_plan_{sid}.json", plan)
    except Exception as exc:
        print(f"ERRO RENDER PLAN V2: {exc}")
        return 1

    print(f"RENDER_PLAN_V2=PASS short_id={sid} scenes={plan['scene_count']} motion=preserved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
