"""Runs Blender and FFmpeg: argument lists only, no shell, no secrets, always stoppable."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

# Only these reach the child processes. The API token in particular does not.
_PASSED_ENV = (
    "PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "LD_LIBRARY_PATH",
    "NVIDIA_VISIBLE_DEVICES", "NVIDIA_DRIVER_CAPABILITIES", "CUDA_VISIBLE_DEVICES", "VK_DRIVER_FILES",
    "VK_ICD_FILENAMES", "EGL_PLATFORM", "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER",
    "__EGL_VENDOR_LIBRARY_DIRS", "__EGL_VENDOR_LIBRARY_FILENAMES",
)  # fmt: skip
_TERMINATE_GRACE_S = 10.0
_POLL_S = 0.1
_MAX_LINE = 4000


class Stop(Enum):
    CANCELLED = "cancelled"
    SHUTDOWN = "shutdown"
    TIMEOUT = "timeout"
    STALLED = "stalled"


@dataclass(slots=True)
class StopSignal:
    """Shared between the API thread that asks for a stop and the worker thread that carries it out."""

    _event: threading.Event = field(default_factory=threading.Event)
    reason: Stop | None = None

    def set(self, reason: Stop) -> None:
        if self.reason is None:
            self.reason = reason
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True, slots=True)
class Finished:
    returncode: int
    stopped: Stop | None
    tail: list[str]

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and self.stopped is None

    def describe(self) -> str:
        if self.stopped:
            return f"stopped ({self.stopped.value})"
        if self.returncode < 0:
            with contextlib.suppress(ValueError):
                return f"killed by {signal.Signals(-self.returncode).name}"
        return f"exit code {self.returncode}"


class JobLog:
    """`worker.log` of one job: our own steps and the raw output of the tools, in order."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def write(self, source: str, line: str) -> None:
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock, self._path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} [{source}] {line}\n")


def child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    return {k: os.environ[k] for k in _PASSED_ENV if k in os.environ} | dict(extra or {})


def run(
    argv: Sequence[str],
    *,
    log: JobLog,
    source: str,
    timeout_s: float,
    stall_timeout_s: float | None = None,
    stop: StopSignal | None = None,
    on_line: Callable[[str], bool] | None = None,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> Finished:
    """Run one program to its end.

    `on_line` sees every output line and returns True when the line means progress; without
    progress for `stall_timeout_s` the program counts as hung.
    """
    log.write(source, "$ " + " ".join(argv))
    process = subprocess.Popen(
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=child_env(env),
        cwd=cwd,
        start_new_session=True,  # own process group, so that helpers die with it
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    started = time.monotonic()
    last_progress = started
    tail: list[str] = []
    failure: list[BaseException] = []

    def drain() -> None:
        nonlocal last_progress
        try:
            for raw in process.stdout or ():
                line = raw.rstrip("\n")[:_MAX_LINE]
                if on_line is not None and on_line(line):
                    last_progress = time.monotonic()
                log.write(source, line)
                tail.append(line)
                del tail[:-40]
        except BaseException as error:  # a full disk must stop the program, not hang it on a full pipe
            failure.append(error)

    reader = threading.Thread(target=drain, name=f"{source}-output", daemon=True)
    reader.start()
    stopped: Stop | None = None
    try:
        while process.poll() is None:
            now = time.monotonic()
            if stop is not None and stop.is_set():
                stopped = stop.reason
            elif failure:
                break
            elif now - started > timeout_s:
                stopped = Stop.TIMEOUT
            elif stall_timeout_s is not None and now - last_progress > stall_timeout_s:
                stopped = Stop.STALLED
            if stopped:
                break
            time.sleep(_POLL_S)
    finally:
        _kill_group(process)
        reader.join(timeout=5)
    if failure:
        raise failure[0]
    result = Finished(process.returncode, stopped, tail)
    log.write(source, f"{result.describe()} after {time.monotonic() - started:.1f} s")
    return result


def _kill_group(process: subprocess.Popen[str]) -> None:
    """End the program and everything it started; ask first, then insist."""
    for sig, patience in ((signal.SIGTERM, _TERMINATE_GRACE_S), (signal.SIGKILL, _TERMINATE_GRACE_S)):
        if process.poll() is not None:
            break
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=patience)
    # The leader is gone, helpers of it may not be.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
