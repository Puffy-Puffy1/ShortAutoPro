#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import time
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", os.path.expanduser("~/ShortAutoPro"))).resolve()
REPORT_DIR = BASE / "reports" / "performance"
_ACTIVE_RUNS: dict[str, str] = {}
_WRITE_LOCK = threading.Lock()
_SHORT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


def _sid(value: str | None = None) -> str:
    sid = str(value or os.getenv("SHORT_ID", "") or "unknown").strip()
    if not _SHORT_ID_RE.fullmatch(sid):
        raise ValueError("short_id deve conter 1-80 caracteres: letras, números, _ ou -")
    return sid


def _path(short_id: str | None = None) -> Path:
    sid = _sid(short_id)
    return REPORT_DIR / f"profile_{sid}.jsonl"


def begin_run(short_id: str, run_id: str | None = None) -> str:
    sid = _sid(short_id)
    rid = str(run_id or f"{int(time.time())}-{os.getpid()}").strip()
    _ACTIVE_RUNS[sid] = rid
    os.environ["SAP_PROFILE_RUN_ID"] = rid
    record(
        "__run_start__",
        0.0,
        short_id=sid,
        category="run",
        run_id=rid,
    )
    return rid


def current_run_id(short_id: str | None = None) -> str:
    return (
        _ACTIVE_RUNS.get(_sid(short_id), "")
        or str(os.getenv("SAP_PROFILE_RUN_ID", "") or "")
    )


def record(
    name: str,
    elapsed_seconds: float,
    *,
    short_id: str | None = None,
    category: str = "runtime",
    run_id: str | None = None,
    **meta: Any,
) -> None:
    try:
        # Validate before creating the report directory or touching any file.
        sid = _sid(short_id)
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "short_id": sid,
            "name": str(name),
            "category": str(category),
            "elapsed_seconds": round(max(0.0, float(elapsed_seconds)), 4),
            "run_id": str(run_id or current_run_id(sid) or ""),
            "meta": meta,
        }
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with _WRITE_LOCK:
            with _path(sid).open("a", encoding="utf-8") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    handle.write(line)
                    handle.flush()
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass


class Timer:
    def __init__(self, name: str, *, short_id: str | None = None, category: str = "runtime", **meta: Any):
        self.name = name
        self.short_id = short_id
        self.category = category
        self.meta = meta
        self.started = 0.0

    def __enter__(self):
        self.started = time.monotonic()
        return self

    def __exit__(self, exc_type, exc, tb):
        record(
            self.name,
            time.monotonic() - self.started,
            short_id=self.short_id,
            category=self.category,
            status="error" if exc is not None else "ok",
            **self.meta,
        )
        return False


def iter_rows(short_id: str):
    path = _path(short_id)
    if not path.is_file():
        return
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if isinstance(item, dict):
                    yield item
    except OSError:
        return


def read(short_id: str) -> list[dict[str, Any]]:
    return list(iter_rows(short_id) or [])


def latest_run_id(short_id: str) -> str:
    latest = ""
    for row in iter_rows(short_id) or ():
        rid = str(row.get("run_id", "") or "")
        if rid:
            latest = rid
    return latest


def summarize(short_id: str, *, run_id: str | None = None) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {
            "count": 0.0,
            "total": 0.0,
            "max": 0.0,
            "cpu_user": 0.0,
            "cpu_system": 0.0,
            "peak_rss_mb": 0.0,
            "resource_count": 0.0,
            "samples": 0.0,
        }
    )
    for row in iter_rows(short_id) or ():
        if run_id and str(row.get("run_id", "") or "") != run_id:
            continue
        if str(row.get("name", "")) == "__run_start__":
            continue
        try:
            elapsed = float(row.get("elapsed_seconds", 0) or 0)
        except (TypeError, ValueError):
            continue
        key = (str(row.get("category", "runtime")), str(row.get("name", "?")))
        stats = groups[key]
        stats["count"] += 1
        stats["total"] += elapsed
        stats["max"] = max(stats["max"], elapsed)
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        if meta.get("resource_metrics_available") is True:
            try:
                stats["cpu_user"] += max(0.0, float(meta.get("cpu_user_seconds") or 0.0))
                stats["cpu_system"] += max(0.0, float(meta.get("cpu_system_seconds") or 0.0))
                stats["peak_rss_mb"] = max(stats["peak_rss_mb"], float(meta.get("peak_rss_mb") or 0.0))
                stats["samples"] += max(0.0, float(meta.get("sample_count") or 0.0))
                stats["resource_count"] += 1
            except (TypeError, ValueError):
                pass
    out = []
    for (category, name), stats in groups.items():
        count = int(stats["count"])
        total = stats["total"]
        if count <= 0:
            continue
        item = {
            "category": category,
            "name": name,
            "count": count,
            "total_seconds": round(total, 3),
            "avg_seconds": round(total / count, 3),
            "max_seconds": round(stats["max"], 3),
        }
        if stats["resource_count"] > 0:
            item.update(
                {
                    "cpu_user_seconds": round(stats["cpu_user"], 3),
                    "cpu_system_seconds": round(stats["cpu_system"], 3),
                    "cpu_seconds": round(stats["cpu_user"] + stats["cpu_system"], 3),
                    "peak_rss_mb": round(stats["peak_rss_mb"], 2),
                    "resource_samples": int(stats["samples"]),
                }
            )
        out.append(item)
    out.sort(key=lambda item: item["total_seconds"], reverse=True)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="ShortAutoPro production performance profiler")
    parser.add_argument("--short-id", required=True)
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--history", action="store_true", help="agrega todas as execuções")
    parser.add_argument("--run-id", default="", help="mostra uma execução específica")
    parser.add_argument("--resources", action="store_true", help="exibe CPU e pico de RAM medidos no processo")
    args = parser.parse_args()

    try:
        sid = _sid(args.short_id)
    except ValueError as exc:
        print(f"PROFILER_ERROR={exc}", file=sys.stderr)
        return 2

    selected_run = ""
    if not args.history:
        selected_run = args.run_id.strip() or latest_run_id(sid)

    rows = summarize(
        sid,
        run_id=selected_run or None,
    )
    print("==============================================")
    print(" SHORTAUTOPRO - PRODUCTION PERFORMANCE")
    print("==============================================")
    print(f"ID: {sid}")
    if selected_run:
        print(f"RUN: {selected_run}")
    elif args.history:
        print("RUN: HISTÓRICO COMPLETO")
    if not rows:
        print("Sem métricas registradas.")
        return 0

    print()
    if args.resources:
        print(f"{'TOTAL':>9} {'AVG':>9} {'CPU':>9} {'PEAK_RSS':>10} {'N':>4}  ETAPA")
        for item in rows[: max(1, args.top)]:
            cpu = f"{item['cpu_seconds']:.2f}s" if "cpu_seconds" in item else "--"
            peak = f"{item['peak_rss_mb']:.1f}MB" if "peak_rss_mb" in item else "--"
            print(
                f"{item['total_seconds']:>9.2f} {item['avg_seconds']:>9.2f} "
                f"{cpu:>9} {peak:>10} {item['count']:>4}  "
                f"{item['category']}/{item['name']}"
            )
    else:
        print(f"{'TOTAL':>10} {'AVG':>10} {'MAX':>10} {'N':>4}  ETAPA")
        for item in rows[: max(1, args.top)]:
            print(
                f"{item['total_seconds']:>10.2f} "
                f"{item['avg_seconds']:>10.2f} "
                f"{item['max_seconds']:>10.2f} "
                f"{item['count']:>4}  "
                f"{item['category']}/{item['name']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
