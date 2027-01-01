"""Drives Blender for one job: GPU first when allowed, CPU when that fails, finished frames are kept."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from . import __version__
from .config import Settings
from .errors import JobCancelled, JobError, WorkerStopping
from .models import ProductionBrief, RenderInfo
from .procs import Finished, JobLog, Stop, StopSignal, run
from .sound.records import Timeline

Device = Literal["gpu", "cpu"]
CRASH_RETRIES = 1  # at the same frame
MAX_CRASH_LINES = 200
_ENGINE = {"gpu": "BLENDER_EEVEE", "cpu": "CYCLES"}


@dataclass(slots=True)
class Attempt:
    """What one Blender process told us."""

    finished: Finished
    start: dict[str, Any] | None = None
    done: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    frames_done: int = 0

    @property
    def ok(self) -> bool:
        return self.finished.ok and self.done is not None


def build_plan(brief: ProductionBrief, settings: Settings, timeline: Timeline | None = None) -> dict[str, Any]:
    """The part of a brief that Blender sees: numbers and on-screen texts, all validated. In a film with sound also when
    something happens in a scene, because the picture follows the voice."""
    width, height = brief.resolution
    timings = (
        [
            {"timing": {"draw": s.draw, "join": s.join, "glide": s.glide, "arrivals": s.arrivals}}
            for s in timeline.scenes
        ]
        if timeline
        else [{}] * len(brief.scenes)
    )
    return {
        "width": width,
        "height": height,
        "fps": brief.fps,
        "seed": brief.seed,
        "fonts_dir": str(settings.fonts_dir),
        "scenes": [
            {"template": s.template, "first": first, "last": last, "params": s.params.model_dump(mode="json")} | timing
            for s, (first, last), timing in zip(brief.scenes, brief.scene_frames(), timings, strict=True)
        ],
    }


def scenes_fingerprint(scenes_dir: Path) -> str:
    digest = hashlib.sha256(__version__.encode())
    for path in sorted(scenes_dir.rglob("*.py")):
        digest.update(path.relative_to(scenes_dir).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def cpu_threads(cpu_max: Path = Path("/sys/fs/cgroup/cpu.max")) -> int:
    """Blender counts the processors of the host; the container may be allowed fewer."""
    count = os.process_cpu_count() or 1
    try:
        quota, period = cpu_max.read_text(encoding="ascii").split()
        return min(count, max(math.ceil(int(quota) / int(period)), 1))
    except (OSError, ValueError):  # no limit is written as "max"
        return count


def blender_argv(
    settings: Settings, plan: Path, out: Path, device: Device, *, frames: tuple[int, int] | None = None,
    blend: Path | None = None, layout: Path | None = None,
) -> list[str]:  # fmt: skip
    argv = [settings.blender_bin, "--background", "--factory-startup", "--offline-mode", "--disable-autoexec"]
    argv += ["--threads", str(cpu_threads())]
    if device == "gpu":
        argv += ["--gpu-backend", "opengl"]  # TrueNAS hosts lack the file that Vulkan drivers are found by
    # Blender reads options from left to right: the exit code has to be set before the script runs.
    argv += ["--python-exit-code", "3", "--python", str(settings.scenes_dir / "render.py"), "--"]
    argv += ["--plan", str(plan), "--out", str(out), "--device", device]
    if frames:
        argv += ["--frames", f"{frames[0]}-{frames[1]}"]
    if blend:
        argv += ["--blend", str(blend)]
    if layout:
        argv += ["--layout", str(layout)]
    return argv


def blender_env(settings: Settings, device: Device) -> dict[str, str]:
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    env = {"HOME": str(settings.cache_dir)}
    if device == "gpu":
        # Only NVIDIA's driver may answer. Otherwise a broken GPU setup silently becomes a software
        # renderer that needs minutes per frame.
        env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(settings.egl_vendor_file)
    return env


def run_blender(
    argv: list[str], *, env: dict[str, str], log: JobLog, stop: StopSignal, timeout_s: float, stall_timeout_s: float,
    on_progress: Callable[[int], None] = lambda _done: None,
) -> Attempt:  # fmt: skip
    messages: dict[str, dict[str, Any]] = {}

    def on_line(line: str) -> bool:
        if not line.startswith("MW_"):
            return False
        kind, _, payload = line.partition(" ")
        try:
            messages[kind] = json.loads(payload)
        except ValueError:
            return False
        if kind == "MW_PROGRESS":
            on_progress(int(messages[kind]["done"]))
        return True

    # A killed Blender leaves its temporary files behind, and a crashed one its report.
    with tempfile.TemporaryDirectory(prefix="render-", ignore_cleanup_errors=True) as folder:
        finished = run(
            argv, log=log, source="blender", timeout_s=timeout_s, stall_timeout_s=stall_timeout_s, stop=stop,
            on_line=on_line, env=env | {"TMPDIR": folder},
        )  # fmt: skip
        for report in Path(folder).glob("*.crash.txt"):
            for line in report.read_text(encoding="utf-8", errors="replace").splitlines()[:MAX_CRASH_LINES]:
                log.write("crash", line)
    done = int(messages.get("MW_PROGRESS", {}).get("done", 0))
    return Attempt(finished, messages.get("MW_START"), messages.get("MW_DONE"), messages.get("MW_ERROR"), done)


def raise_if_stopped(finished: Finished) -> None:
    if finished.stopped is Stop.CANCELLED:
        raise JobCancelled
    if finished.stopped is Stop.SHUTDOWN:
        raise WorkerStopping


class Renderer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.code_fingerprint = scenes_fingerprint(settings.scenes_dir)

    @property
    def devices(self) -> tuple[Device, ...]:
        choices: dict[str, tuple[Device, ...]] = {"auto": ("gpu", "cpu"), "gpu": ("gpu",), "cpu": ("cpu",)}
        return choices[self.settings.render_device]

    def render(
        self, brief: ProductionBrief, job_dir: Path, log: JobLog, stop: StopSignal,
        on_progress: Callable[[int], None], warn: Callable[[str], None], timeline: Timeline | None = None,
    ) -> RenderInfo:  # fmt: skip
        plan = build_plan(brief, self.settings, timeline)
        plan_path = job_dir / "plan.json"
        plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
        deadline = time.monotonic() + self.settings.render_timeout_s
        last_failure = "no device is allowed"
        for device in self.devices:
            # Frames may only be reused by the same scene code, plan and engine; anything else would
            # show as a jump in the film.
            identity = f"{self.code_fingerprint}{json.dumps(plan, sort_keys=True)}{device}"
            frames_dir = job_dir / "renders" / f"{device}-{hashlib.sha256(identity.encode()).hexdigest()[:12]}"
            argv = blender_argv(
                self.settings, plan_path, frames_dir, device,
                blend=job_dir / "scene.blend", layout=job_dir / "layout.json",
            )  # fmt: skip
            # Failures at the same place. A run that got further starts the count again, but not after a
            # hang: at ten minutes each, those would use up the whole time limit before the CPU gets its turn.
            failures = reached = 0
            while failures <= CRASH_RETRIES:
                result = run_blender(
                    argv, env=blender_env(self.settings, device), log=log, stop=stop, timeout_s=max(deadline - time.monotonic(), 1),
                    stall_timeout_s=self.settings.stall_timeout_s, on_progress=on_progress,
                )  # fmt: skip
                raise_if_stopped(result.finished)
                if result.ok:
                    return self._info(result, device, job_dir, frames_dir)
                if result.finished.stopped is Stop.TIMEOUT:
                    raise JobError("render_timeout", f"not finished within {self.settings.render_timeout_s:g} s")
                code = result.error["code"] if result.error else None
                if code == "gpu_unavailable":
                    last_failure = result.error["message"]
                    break
                if code and code != "render_failed":  # the brief cannot be drawn; trying again changes nothing
                    raise JobError(code, result.error["message"])
                last_failure = result.error["message"] if result.error else _crash_text(result.finished)
                further = result.frames_done > reached and result.finished.stopped is None
                failures = 1 if further else failures + 1
                reached = max(reached, result.frames_done)
                log.write("worker", f"rendering on {device} failed after {reached} frames: {last_failure}")
            if device != self.devices[-1]:
                warn(f"GPU rendering failed, using the CPU instead: {last_failure}")
        raise JobError("render_failed", last_failure)

    def _info(self, result: Attempt, device: Device, job_dir: Path, frames_dir: Path) -> RenderInfo:
        start, done = result.start or {}, result.done or {}
        rendered, seconds = int(done.get("rendered", 0)), float(done.get("seconds", 0.0))
        return RenderInfo(
            engine=start.get("engine", _ENGINE[device]),
            device=device,
            renderer=start.get("renderer", "unknown"),
            blender_version=start.get("blender_version", "unknown"),
            frames_dir=frames_dir.relative_to(job_dir.parent.parent).as_posix(),
            seconds=seconds,
            seconds_per_frame=round(seconds / rendered, 3) if rendered else None,
        )


def _crash_text(finished: Finished) -> str:
    """The last line that looks like a cause, for people who read the notification and not the log."""
    cause = next((line for line in reversed(finished.tail) if "Error" in line or "error" in line), "")
    return f"Blender ended with {finished.describe()}" + (f": {cause.strip()}" if cause else "")
