#!/usr/bin/env python3
"""Execute ShortAutoPro client jobs safely and resumably.

Jobs are created by client_job_create.py and live under the ignored runtime
reports/evolution/client_jobs directory. English production is intentionally
blocked until its dedicated future phase.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
from subprocess_guard import run_group
from runtime_config import env_int
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

BASE = Path(os.getenv("SHORTAUTOPRO_BASE", os.path.expanduser("~/ShortAutoPro"))).resolve()
JOBS = BASE / "reports" / "evolution" / "client_jobs"
PROFILE_RUN = BASE / "profile_run.sh"
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


def validate_safe_id(value: str, *, field: str = "id") -> str:
    """Validate an identifier before it is used in a filesystem path."""
    safe = str(value or "").strip()
    if not _SAFE_ID_RE.fullmatch(safe):
        raise ValueError(f"{field} deve conter 1-80 caracteres: letras, números, _ ou -")
    return safe


def _validated_job_path(path: Path) -> Path:
    root = JOBS.expanduser().resolve()
    candidate = Path(path).expanduser().resolve()
    if candidate.parent != root or candidate.suffix.lower() != ".json":
        raise SystemExit("ERRO: caminho do job fora do diretório permitido.")
    return candidate


class ClientJobLock:
    """Exclusive cross-process lock for one client job JSON and its items."""

    def __init__(self, job_id: str):
        self.job_id = validate_safe_id(job_id, field="job_id")
        self.path = BASE / ".locks" / "client_jobs" / f"{self.job_id}.lock"
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.handle.close()
            self.handle = None
            raise RuntimeError(f"CLIENT_JOB_LOCK_ACTIVE: {self.job_id}") from exc
        try:
            self.handle.seek(0)
            self.handle.truncate()
            self.handle.write(json.dumps({
                "job_id": self.job_id,
                "pid": os.getpid(),
                "started_at": now_iso(),
            }))
            self.handle.flush()
        except BaseException:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None
            raise
        return self

    def __exit__(self, *_):
        if self.handle is not None:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def load_job(job_id: str | None) -> tuple[Path, dict[str, Any]]:
    if job_id:
        try:
            safe_job_id = validate_safe_id(job_id, field="job_id")
        except ValueError as exc:
            raise SystemExit(f"ERRO: {exc}") from exc
        path = _validated_job_path(JOBS / f"{safe_job_id}.json")
    else:
        candidates = sorted(JOBS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if JOBS.exists() else []
        if not candidates:
            raise SystemExit("ERRO: nenhum job de cliente encontrado.")
        path = _validated_job_path(candidates[0])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SystemExit(f"ERRO: job inválido ({path}): {exc}")
    if not isinstance(data, dict):
        raise SystemExit("ERRO: job precisa ser um objeto JSON.")
    return path, data


def sanitize_id(value: str) -> str:
    clean = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in value)
    return clean[:60].strip("_") or "client"


def validate_job(job: dict[str, Any]) -> None:
    required = ("job_id", "client", "topic", "quantity", "profile")
    missing = [key for key in required if not str(job.get(key, "")).strip()]
    if missing:
        raise SystemExit("ERRO: job incompleto: " + ", ".join(missing))
    try:
        qty = int(job.get("quantity"))
    except (TypeError, ValueError):
        raise SystemExit("ERRO: quantity inválida.")
    if not 1 <= qty <= 100:
        raise SystemExit("ERRO: quantity precisa estar entre 1 e 100.")
    language = str(job.get("language", "pt-BR")).strip() or "pt-BR"
    if not language.lower().startswith("pt"):
        raise SystemExit("ERRO: jobs em inglês estão desabilitados nesta fase; use PT-BR.")
    try:
        validate_safe_id(job["job_id"], field="job_id")
    except ValueError as exc:
        raise SystemExit(f"ERRO: {exc}") from exc
    if not PROFILE_RUN.is_file():
        raise SystemExit(f"ERRO: profile_run.sh não encontrado: {PROFILE_RUN}")


def ensure_items(job: dict[str, Any]) -> list[dict[str, Any]]:
    qty = int(job["quantity"])
    old_items = job.get("items", []) if isinstance(job.get("items"), list) else []
    by_index = {
        int(item.get("index")): item
        for item in old_items
        if isinstance(item, dict) and str(item.get("index", "")).isdigit()
    }
    items = []
    for index in range(1, qty + 1):
        item = by_index.get(index, {"index": index, "status": "PENDING"})
        items.append(item)
    job["items"] = items
    return items


def output_ok(short_id: str) -> bool:
    try:
        short_id = validate_safe_id(short_id, field="short_id")
    except ValueError:
        return False
    video = BASE / "videos" / f"short_v6_{short_id}.mp4"
    quality = BASE / "manifests" / f"{short_id}_quality.json"
    if not video.is_file() or video.stat().st_size <= 0 or not quality.is_file():
        return False
    try:
        data = json.loads(quality.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and bool(data.get("approved"))


def all_items_approved(items: list[dict[str, Any]]) -> bool:
    return all(
        item.get("status") == "PASS"
        and output_ok(str(item.get("short_id")))
        for item in items
    )


def _run_job_unlocked(path: Path, job: dict[str, Any], execute: bool) -> int:
    validate_job(job)
    path = _validated_job_path(path)
    job_id = validate_safe_id(job["job_id"], field="job_id")
    if path.stem != job_id:
        raise SystemExit("ERRO: job_id não corresponde ao nome do arquivo.")
    items = ensure_items(job)
    profile = str(job.get("profile", "default")).strip() or "default"
    topic = str(job.get("topic", "")).strip()
    language = "pt-BR"
    topic_mode = str(job.get("topic_mode", "theme")).strip().lower()
    if topic_mode not in {"theme", "exact"}:
        raise SystemExit("ERRO: topic_mode precisa ser theme ou exact.")

    # Validate every production ID before the first status write or filesystem check.
    for item in items:
        index = int(item["index"])
        sid = item.get("short_id") or f"client_{job_id}_{index:03d}"
        try:
            item["short_id"] = validate_safe_id(sid, field="short_id")
        except ValueError as exc:
            raise SystemExit(f"ERRO: {exc}") from exc

    print("========================================")
    print(" SHORTAUTOPRO - CLIENT JOB RUNNER")
    print("========================================")
    print(f"Job: {job_id}")
    print(f"Cliente: {job['client']}")
    print(f"Tema/assunto: {topic}")
    print(f"Modo: {topic_mode}")
    print(f"Perfil: {profile}")
    print(f"Quantidade: {job['quantity']}")
    print(f"Execução real: {'SIM' if execute else 'NÃO (dry-run)'}")
    print()

    job["status"] = "RUNNING" if execute else "DRY_RUN"
    job["updated_at"] = now_iso()
    atomic_json(path, job)

    for item in items:
        index = int(item["index"])
        sid = str(item["short_id"])

        if item.get("status") == "PASS" and output_ok(sid):
            print(f"[{index}/{job['quantity']}] já aprovado: {sid} — pulando.")
            continue

        print(f"[{index}/{job['quantity']}] {sid}")
        if not execute:
            print(f"  DRY-RUN: bash profile_run.sh {profile}")
            continue

        env = os.environ.copy()
        env["SHORT_ID"] = sid
        env["SAP_CHANNEL_PROFILE"] = profile
        env["SHORT_LANGUAGE"] = language
        if topic_mode == "exact":
            env["SHORT_TOPIC_EXACT"] = topic
            env.pop("SHORT_TEMA", None)
        else:
            env["SHORT_TEMA"] = topic
            env.pop("SHORT_TOPIC_EXACT", None)

        item["status"] = "RUNNING"
        item["started_at"] = now_iso()
        item["attempts"] = int(item.get("attempts", 0) or 0) + 1
        atomic_json(path, job)

        job_timeout = env_int("SAP_CLIENT_JOB_TIMEOUT", 7200, 600, 21600)

        try:
            result = run_group(
                ["bash", str(PROFILE_RUN), profile],
                cwd=str(BASE),
                env=env,
                timeout=job_timeout,
            )
            returncode = int(result.returncode)
        except subprocess.TimeoutExpired:
            returncode = 124
            print(
                f"  TIMEOUT: produção excedeu {job_timeout}s."
            )

        item["finished_at"] = now_iso()
        item["returncode"] = returncode
        if returncode == 0 and output_ok(sid):
            item["status"] = "PASS"
            item["video"] = str(BASE / "videos" / f"short_v6_{sid}.mp4")
            print(f"  PASS: {item['video']}")
        else:
            item["status"] = "FAIL"
            job["status"] = "PARTIAL"
            job["updated_at"] = now_iso()
            atomic_json(path, job)
            print(f"  FAIL: retorno={returncode}. Job preservado para retomada.")
            return returncode or 1
        job["updated_at"] = now_iso()
        atomic_json(path, job)

    approved = all_items_approved(items)
    if approved:
        job["status"] = "PASS"
        job.setdefault("completed_at", now_iso())
    elif not execute:
        job["status"] = "QUEUED"
    else:
        job["status"] = "PARTIAL"
    job["updated_at"] = now_iso()
    atomic_json(path, job)
    print()
    print(f"JOB_STATUS={job['status']}")
    return 0 if job["status"] in {"PASS", "QUEUED"} else 1


def run_job(path: Path, job: dict[str, Any], execute: bool) -> int:
    try:
        job_id = validate_safe_id(job.get("job_id"), field="job_id")
    except (AttributeError, ValueError) as exc:
        raise SystemExit(f"ERRO: {exc}") from exc
    safe_path = _validated_job_path(path)
    if safe_path.stem != job_id:
        raise SystemExit("ERRO: job_id não corresponde ao nome do arquivo.")
    with ClientJobLock(job_id):
        # Reload under the lock so an invocation that read the file before
        # another runner finished cannot overwrite a newer persisted state.
        try:
            current_job = json.loads(safe_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SystemExit(f"ERRO: não foi possível reler o job após adquirir o lock: {exc}") from exc
        if not isinstance(current_job, dict):
            raise SystemExit("ERRO: job precisa ser um objeto JSON.")
        try:
            current_job_id = validate_safe_id(current_job.get("job_id"), field="job_id")
        except ValueError as exc:
            raise SystemExit(f"ERRO: {exc}") from exc
        if current_job_id != job_id:
            raise SystemExit("ERRO: job_id mudou antes da execução.")
        return _run_job_unlocked(safe_path, current_job, execute)


def main() -> int:
    parser = argparse.ArgumentParser(description="ShortAutoPro client job runner")
    parser.add_argument("--job-id", default=None)
    parser.add_argument("--execute", action="store_true", help="run production; default is dry-run")
    args = parser.parse_args()
    path, job = load_job(args.job_id)
    return run_job(path, job, args.execute)


if __name__ == "__main__":
    raise SystemExit(main())
