#!/usr/bin/env python3
"""Process helpers that terminate the full subprocess group on timeout."""

from __future__ import annotations

import locale
import os
import signal
import subprocess
import tempfile
import threading
import time
from typing import Any


def stop_group(
    proc: subprocess.Popen,
    *,
    grace_timeout: float = 3,
) -> tuple[Any, Any]:
    """Stop and reap a process group, including descendants after leader exit."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        output = proc.communicate(timeout=max(0.1, float(grace_timeout)))
    except subprocess.TimeoutExpired:
        output = None
    finally:
        # The leader can exit on TERM while a descendant ignores it. Always
        # signal the process group after the grace period, not just when the
        # leader itself is still waiting.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    return proc.communicate() if output is None else output


def _stop_group(proc: subprocess.Popen) -> tuple[Any, Any]:
    """Backward-compatible internal alias."""
    return stop_group(proc)


class _ProcessGroupSampler:
    """Sample aggregate CPU time and RSS for a Linux process group."""

    def __init__(self, process_group_id: int, *, interval_seconds: float = 0.1):
        self.process_group_id = int(process_group_id)
        self.interval_seconds = max(0.025, float(interval_seconds))
        self.available = os.name == "posix" and os.path.isdir("/proc")
        try:
            self._clock_ticks = int(os.sysconf("SC_CLK_TCK"))
            self._page_size = int(os.sysconf("SC_PAGE_SIZE"))
        except (OSError, ValueError, AttributeError):
            self._clock_ticks = 100
            self._page_size = 4096
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._sample_count = 0
        self._peak_rss_bytes = 0
        # Keep the highest observed lifetime counters per PID identity. Summing
        # this history preserves CPU from children that exit between samples and
        # from sequential helper processes in the same process group.
        self._process_cpu_ticks: dict[tuple[int, int], tuple[int, int]] = {}
        self._max_user_ticks = 0
        self._max_system_ticks = 0

    def _sample(self) -> None:
        if not self.available:
            return
        rss_pages = 0
        current_processes: dict[tuple[int, int], tuple[int, int]] = {}
        found = False
        try:
            with os.scandir("/proc") as entries:
                for entry in entries:
                    if not entry.name.isdigit():
                        continue
                    try:
                        stat_path = os.path.join(entry.path, "stat")
                        with open(stat_path, "r", encoding="utf-8") as handle:
                            stat_line = handle.read()
                        close = stat_line.rfind(")")
                        if close < 0:
                            continue
                        fields = stat_line[close + 1 :].split()
                        # After comm: state, ppid, pgrp, ..., utime, stime,
                        # ..., starttime, ..., rss.
                        if len(fields) <= 21 or int(fields[2]) != self.process_group_id:
                            continue
                        identity = (int(entry.name), max(0, int(fields[19])))
                        current_processes[identity] = (
                            max(0, int(fields[11])),
                            max(0, int(fields[12])),
                        )
                        rss_pages += max(0, int(fields[21]))
                        found = True
                    except (OSError, ValueError, IndexError):
                        continue
        except OSError:
            self.available = False
            return
        if not found:
            return
        with self._lock:
            self._sample_count += 1
            self._peak_rss_bytes = max(self._peak_rss_bytes, rss_pages * self._page_size)
            for identity, counters in current_processes.items():
                previous = self._process_cpu_ticks.get(identity, (0, 0))
                self._process_cpu_ticks[identity] = (
                    max(previous[0], counters[0]),
                    max(previous[1], counters[1]),
                )
            # /proc counters are cumulative for each process lifetime. Summing
            # their highest observations avoids losing completed child processes.
            user_ticks = sum(item[0] for item in self._process_cpu_ticks.values())
            system_ticks = sum(item[1] for item in self._process_cpu_ticks.values())
            self._max_user_ticks = max(self._max_user_ticks, user_ticks)
            self._max_system_ticks = max(self._max_system_ticks, system_ticks)

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval_seconds):
            self._sample()

    def start(self) -> None:
        if not self.available:
            return
        self._sample()
        self._thread = threading.Thread(target=self._run, name="sap-proc-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, Any]:
        if self._thread is not None:
            self._stop_event.set()
            self._thread.join()
            self._sample()
        with self._lock:
            samples = self._sample_count
            peak_rss = self._peak_rss_bytes
            user_ticks = self._max_user_ticks
            system_ticks = self._max_system_ticks
        available = self.available and samples > 0
        return {
            "available": available,
            "sampling_interval_seconds": self.interval_seconds,
            "sample_count": samples,
            "peak_rss_bytes": peak_rss if available else None,
            "peak_rss_mb": round(peak_rss / (1024 * 1024), 2) if available else None,
            "cpu_user_seconds": round(user_ticks / self._clock_ticks, 4) if available else None,
            "cpu_system_seconds": round(system_ticks / self._clock_ticks, 4) if available else None,
        }

def _read_bounded_tail(handle: Any, limit: int, *, text: bool) -> str | bytes:
    """Read only the last limit bytes from a temporary output stream."""
    handle.flush()
    handle.seek(0, os.SEEK_END)
    size = handle.tell()
    handle.seek(max(0, size - limit))
    data = handle.read(limit)
    if text:
        encoding = locale.getpreferredencoding(False) or "utf-8"
        return data.decode(encoding, errors="replace")
    return data


def _run_group_bounded_capture(
    command: list[str],
    *,
    cwd: str | os.PathLike[str] | None,
    env: dict[str, str] | None,
    timeout: float | None,
    check: bool,
    text: bool,
    max_output_bytes: int,
    collect_metrics: bool = False,
) -> subprocess.CompletedProcess:
    """Capture command output on disk while retaining only bounded tails in RAM."""
    with tempfile.TemporaryFile(mode="w+b") as stdout_file, tempfile.TemporaryFile(
        mode="w+b"
    ) as stderr_file:
        started = time.monotonic()
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=stdout_file,
            stderr=stderr_file,
            start_new_session=True,
        )
        sampler = _ProcessGroupSampler(proc.pid) if collect_metrics else None
        if sampler is not None:
            sampler.start()
        try:
            proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _stop_group(proc)
            metrics = sampler.stop() if sampler is not None else None
            timeout_error = subprocess.TimeoutExpired(
                command, timeout,
                output=_read_bounded_tail(stdout_file, max_output_bytes, text=text),
                stderr=_read_bounded_tail(stderr_file, max_output_bytes, text=text),
            )
            if metrics is not None:
                timeout_error.process_metrics = metrics
                timeout_error.elapsed_seconds = time.monotonic() - started
            raise timeout_error from exc
        except BaseException:
            # Ctrl+C and unexpected communication errors must not orphan children.
            _stop_group(proc)
            if sampler is not None:
                sampler.stop()
            raise

        elapsed = time.monotonic() - started
        metrics = sampler.stop() if sampler is not None else None
        output = _read_bounded_tail(stdout_file, max_output_bytes, text=text)
        stderr = _read_bounded_tail(stderr_file, max_output_bytes, text=text)

    result = subprocess.CompletedProcess(command, proc.returncode, output, stderr)
    if metrics is not None:
        result.process_metrics = metrics
        result.elapsed_seconds = elapsed
    if check and result.returncode:
        error = subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )
        if metrics is not None:
            error.process_metrics = metrics
            error.elapsed_seconds = elapsed
        raise error
    return result


def run_group(
    command: list[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    check: bool = False,
    capture_output: bool = False,
    text: bool = False,
    stdout: Any = None,
    stderr: Any = None,
    max_output_bytes: int | None = None,
    collect_metrics: bool = False,
) -> subprocess.CompletedProcess:
    if not isinstance(collect_metrics, bool):
        raise ValueError("collect_metrics must be a boolean")
    if max_output_bytes is not None:
        if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int) or max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be a positive integer")
        if not capture_output:
            raise ValueError("max_output_bytes requires capture_output=True")
        if stdout is not None or stderr is not None:
            raise ValueError("stdout/stderr cannot be combined with capture_output")
        return _run_group_bounded_capture(
            command,
            cwd=cwd,
            env=env,
            timeout=timeout,
            check=check,
            text=text,
            max_output_bytes=max_output_bytes,
            collect_metrics=collect_metrics,
        )

    if capture_output:
        if stdout is not None or stderr is not None:
            raise ValueError("stdout/stderr cannot be combined with capture_output")
        stdout = subprocess.PIPE
        stderr = subprocess.PIPE

    started = time.monotonic()
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=stdout,
        stderr=stderr,
        text=text,
        start_new_session=True,
    )
    sampler = _ProcessGroupSampler(proc.pid) if collect_metrics else None
    if sampler is not None:
        sampler.start()
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out, err = _stop_group(proc)
        metrics = sampler.stop() if sampler is not None else None
        timeout_error = subprocess.TimeoutExpired(command, timeout, output=out, stderr=err)
        if metrics is not None:
            timeout_error.process_metrics = metrics
            timeout_error.elapsed_seconds = time.monotonic() - started
        raise timeout_error from exc
    except BaseException:
        # Ctrl+C and unexpected communication errors must not orphan FFmpeg.
        _stop_group(proc)
        if sampler is not None:
            sampler.stop()
        raise

    elapsed = time.monotonic() - started
    metrics = sampler.stop() if sampler is not None else None
    result = subprocess.CompletedProcess(command, proc.returncode, out, err)
    if metrics is not None:
        result.process_metrics = metrics
        result.elapsed_seconds = elapsed
    if check and result.returncode:
        error = subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )
        if metrics is not None:
            error.process_metrics = metrics
            error.elapsed_seconds = elapsed
        raise error
    return result


def check_output_group(
    command: list[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    text: bool = False,
    stderr: Any = None,
) -> str | bytes:
    result = run_group(
        command,
        cwd=cwd,
        env=env,
        timeout=timeout,
        check=True,
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=text,
    )
    return result.stdout
