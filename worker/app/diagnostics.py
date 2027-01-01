"""One tiny picture at start-up tells whether this container can render, and on what."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from .config import Settings
from .models import GpuHealth, ProductionBrief, VoiceHealth
from .procs import JobLog, StopSignal, child_env
from .render import blender_argv, blender_env, build_plan, run_blender
from .sound import speech

logger = logging.getLogger("diagnostics")

_TIMEOUT_S = 300
_NO_GPU = "GPU rendering is not available"
_NO_VOICE = "the voice does not work"
_BRIEF = ProductionBrief.model_validate(
    {
        "job_id": "diagnostic",
        "topic": "Worker diagnostic",
        "duration_seconds": 5,
        "resolution": [270, 480],
        "fps": 24,
        "script": "Worker diagnostic picture.",
        "scenes": [{"template": "resultant_wave", "duration_seconds": 5, "params": {"headline": "Diagnostic"}}],
    }
)


class Diagnostics:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.blender_version: str | None = None
        self.ffmpeg_version: str | None = None
        self.problems: list[str] = []
        self.can_render = True  # until the first test picture says otherwise
        disabled = settings.render_device == "cpu"
        self.gpu = GpuHealth(state="disabled" if disabled else "pending")
        self.voice = VoiceHealth(state="pending")

    def run(self, stop: StopSignal) -> None:
        self.blender_version = _version(self.settings.blender_bin, "--version")
        self.ffmpeg_version = _version(self.settings.ffmpeg_bin, "-version")
        self.problems = [
            f"{name} does not start"
            for name, version in (("Blender", self.blender_version), ("FFmpeg", self.ffmpeg_version))
            if version is None
        ]
        folder = self.settings.diagnostics_dir
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "worker.log").unlink(missing_ok=True)
        works = []
        if self.settings.render_device != "cpu":
            self.gpu = self._gpu(folder, stop)
            works.append(self.gpu.state == "available")
            if not works[-1]:
                fallback = "no job can run" if self.settings.render_device == "gpu" else "jobs run on the CPU, slowly"
                self.problems.append(f"{_NO_GPU}: {fallback}")
        if self.settings.render_device != "gpu":
            error = self._picture(folder, "cpu", stop)[1]
            works.append(error is None)
            if error:
                self.problems.append(f"CPU rendering failed: {error}")
        if stop.is_set():
            return
        self.can_render = any(works) and self.ffmpeg_version is not None
        self.check_voice(stop)
        logger.info("diagnostics finished", extra={"gpu": self.gpu.model_dump(), "problems": self.problems})

    def gpu_worked(self, renderer: str) -> None:
        """A finished job proves more than the test picture, which may have met a card that was still busy."""
        if self.gpu.state != "available":
            self.gpu = GpuHealth(state="available", renderer=renderer)
            self.problems = [p for p in self.problems if not p.startswith(_NO_GPU)]
            self.can_render = self.ffmpeg_version is not None

    def check_voice(self, stop: StopSignal) -> None:
        """Also later again: the first try may have met a server that was busy."""
        model, error = speech.check(self.settings, JobLog(self.settings.diagnostics_dir / "worker.log"), stop)
        if stop.is_set():
            return
        if not error:
            self.voice_worked(model)
            return
        self.voice = VoiceHealth(state="unavailable", model=model, detail=error)
        self.problems = [p for p in self.problems if not p.startswith(_NO_VOICE)]
        self.problems.append(f"{_NO_VOICE}: briefs with a narrator fail, all others render")

    def voice_worked(self, model: str | None) -> None:
        """A narration that was spoken proves more than the check."""
        if self.voice.state != "available":
            self.voice = VoiceHealth(state="available", model=model)
            self.problems = [p for p in self.problems if not p.startswith(_NO_VOICE)]

    def _gpu(self, folder: Path, stop: StopSignal) -> GpuHealth:
        renderer, error = self._picture(folder, "gpu", stop)
        if error:
            return GpuHealth(state="unavailable", renderer=renderer, detail=error)
        return GpuHealth(state="available", renderer=renderer)

    def _picture(self, folder: Path, device, stop: StopSignal) -> tuple[str | None, str | None]:
        """Renders one frame into the diagnostics folder; returns the renderer and what went wrong."""
        plan = folder / "plan.json"
        plan.write_text(json.dumps(build_plan(_BRIEF, self.settings)), encoding="utf-8")
        out = folder / device
        for old in out.glob("*.png"):
            old.unlink()
        result = run_blender(
            blender_argv(self.settings, plan, out, device, frames=(60, 60)),
            env=blender_env(self.settings, device), log=JobLog(folder / "worker.log"), stop=stop, timeout_s=_TIMEOUT_S, stall_timeout_s=_TIMEOUT_S,
        )  # fmt: skip
        renderer = result.start["renderer"] if result.start else None
        if result.ok:
            return renderer, None
        return renderer, result.error["message"] if result.error else f"Blender ended with {result.finished.describe()}"


def _version(binary: str, flag: str) -> str | None:
    try:
        result = subprocess.run(
            [binary, flag],
            capture_output=True,
            text=True,
            timeout=60,
            env=child_env(),
            stdin=subprocess.DEVNULL,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip().splitlines()[0] if result.stdout.strip() else None
