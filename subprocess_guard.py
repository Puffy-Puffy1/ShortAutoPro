#!/usr/bin/env python3
"""Process helpers that terminate the full subprocess group on timeout."""

from __future__ import annotations

import locale
import os
import signal
import subprocess
import tempfile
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
) -> subprocess.CompletedProcess:
    """Capture command output on disk while retaining only bounded tails in RAM."""
    with tempfile.TemporaryFile(mode="w+b") as stdout_file, tempfile.TemporaryFile(
        mode="w+b"
    ) as stderr_file:
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=stdout_file,
            stderr=stderr_file,
            start_new_session=True,
        )
        try:
            proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _stop_group(proc)
            output = _read_bounded_tail(stdout_file, max_output_bytes, text=text)
            stderr = _read_bounded_tail(stderr_file, max_output_bytes, text=text)
            raise subprocess.TimeoutExpired(
                command, timeout, output=output, stderr=stderr
            ) from exc
        except BaseException:
            # Ctrl+C and unexpected communication errors must not orphan children.
            _stop_group(proc)
            raise

        output = _read_bounded_tail(stdout_file, max_output_bytes, text=text)
        stderr = _read_bounded_tail(stderr_file, max_output_bytes, text=text)

    result = subprocess.CompletedProcess(command, proc.returncode, output, stderr)
    if check and result.returncode:
        raise subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )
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
) -> subprocess.CompletedProcess:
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
        )

    if capture_output:
        if stdout is not None or stderr is not None:
            raise ValueError("stdout/stderr cannot be combined with capture_output")
        stdout = subprocess.PIPE
        stderr = subprocess.PIPE

    proc = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=stdout,
        stderr=stderr,
        text=text,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out, err = _stop_group(proc)
        raise subprocess.TimeoutExpired(command, timeout, output=out, stderr=err) from exc
    except BaseException:
        # Ctrl+C and unexpected communication errors must not orphan FFmpeg.
        _stop_group(proc)
        raise

    result = subprocess.CompletedProcess(command, proc.returncode, out, err)
    if check and result.returncode:
        raise subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )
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
