"""The queue: takes jobs in order, moves each through its states and survives restarts."""

from __future__ import annotations

import errno
import logging
import shutil
import threading
import time
from collections import deque
from pathlib import Path

from . import __version__
from .captions import build_cues, slowest_reading_speed, to_srt
from .config import Settings
from .diagnostics import Diagnostics
from .encode import encode
from .errors import JobCancelled, JobError, WorkerStopping
from .fonts import BOLD, REGULAR, Font, plain
from .models import (
    Artifact,
    AudioInfo,
    ErrorInfo,
    JobManifest,
    JobStatus,
    ProductionBrief,
    Progress,
    TakeawayScene,
)
from .procs import JobLog, Stop, StopSignal
from .qc import inspect
from .render import Renderer
from .sound import film, speech
from .sound.records import Timeline
from .sound.words import Unspeakable
from .store import CorruptJob, JobNotFound, JobStore, WorkspaceLock, sha256_file, utcnow, write_atomic

logger = logging.getLogger("worker")

MAX_READING_SPEED = 21  # characters per second
_MANIFEST_INTERVAL_S = 1.0
_RETRY_S = 30.0
_VOICE_RETRY_S = 300.0  # so long after a failed check of the voice it is tried again, when there is nothing else to do
# Room for a point next to its number, and the smallest size (scenes/templates/takeaway.py, scenes/lib/style.py).
POINT_WIDTH_PX, POINT_MIN_EM_PX = 564, 44
_ARTIFACTS: tuple[tuple[str, str, str], ...] = (
    ("video", "exports/final.mp4", "video/mp4"),
    ("thumbnail", "exports/thumbnail.png", "image/png"),
    ("captions", "exports/captions.srt", "application/x-subrip"),
    ("timeline", "audio/timeline.json", "application/json"),
    ("qc_report", "qc.json", "application/json"),
    ("layout_report", "layout.json", "application/json"),
    ("blend", "scene.blend", "application/x-blender"),
    ("brief", "input.json", "application/json"),
    ("log", "worker.log", "text/plain"),
)


class QueueFull(Exception):
    pass


class DiskFull(Exception):
    pass


class BriefConflict(Exception):
    """The job id is taken by a different brief."""


class UnsupportedCharacters(Exception):
    """The font has no letters for these."""


class TextTooLong(Exception):
    """This text does not fit on the screen at a size that can be read."""


class UnspeakableText(Exception):
    """The voice has no words for these signs."""


class Worker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = JobStore(settings.workspace_root)
        self.renderer = Renderer(settings)
        self.diagnostics = Diagnostics(settings)
        self._fonts = [Font(settings.fonts_dir / name) for name in (REGULAR, BOLD)]
        self._workspace_lock = WorkspaceLock(settings.workspace_root)
        self._changed = threading.Condition(threading.RLock())
        self._queue: deque[str] = deque()
        self._active: dict[str, StopSignal] = {}
        self._stopping = StopSignal()
        self._threads: list[threading.Thread] = []
        self.job_problems: dict[str, str] = {}  # jobs whose folder cannot be read or written
        self._cancelled: dict[str, StopSignal] = {}  # stopped, but the disk was too full to write it down

    # --- life cycle -----------------------------------------------------------------------------

    def start(self) -> None:
        self.settings.workspace_root.mkdir(parents=True, exist_ok=True)
        if not self._workspace_lock.acquire():
            raise RuntimeError(f"another worker already uses {self.settings.workspace_root}")
        self.store.prepare()
        self._recover()
        for number in range(self.settings.max_concurrent_renders):
            thread = threading.Thread(target=self._loop, args=(number == 0,), name=f"render-{number}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, patience_s: float = 25.0) -> None:
        """Stop rendering now; running jobs return to the queue and continue after the next start."""
        with self._changed:
            self._stopping.set(Stop.SHUTDOWN)
            for signal in self._active.values():
                signal.set(Stop.SHUTDOWN)
            self._changed.notify_all()
        deadline = time.monotonic() + patience_s
        for thread in self._threads:
            thread.join(max(deadline - time.monotonic(), 0.1))
        self._workspace_lock.release()

    def _recover(self) -> None:
        """Only reads: a full disk must not keep the API from starting and saying so."""
        for manifest in self.store.unfinished(self.job_problems):
            self._queue.append(manifest.job_id)
            logger.info("job recovered", extra={"job_id": manifest.job_id, "status": manifest.status})

    def _note_interruption(self, manifest: JobManifest) -> None:
        """This job was left in the middle, perhaps because of itself: do not let one job loop forever."""
        manifest.interruptions += 1
        if manifest.interruptions > self.settings.max_interruptions:
            manifest.status = JobStatus.FAILED
            manifest.error = ErrorInfo(
                code="interrupted_too_often",
                message=f"interrupted {manifest.interruptions} times, most likely out of memory or disk space",
                log=self._log_path(manifest.job_id),
            )
        else:
            manifest.status = JobStatus.QUEUED

    # --- API side -------------------------------------------------------------------------------

    def submit(self, brief: ProductionBrief) -> tuple[JobManifest, bool]:
        """Returns the job and whether it was known before."""
        with self._changed:
            try:
                return self._existing(brief), True
            except JobNotFound:
                pass
            if missing := sorted({c for font in self._fonts for c in font.missing(brief.texts())}):
                raise UnsupportedCharacters(", ".join(f"{c} (U+{ord(c):04X})" for c in missing[:20]))
            for point in brief.points():
                if self._fonts[0].width(plain(point), POINT_MIN_EM_PX) > POINT_WIDTH_PX:
                    raise TextTooLong(point)
            try:
                speech.texts(brief, self._fonts[1])
            except Unspeakable as error:
                raise UnspeakableText(str(error)) from None
            if len(self._queue) >= self.settings.max_queued_jobs:
                raise QueueFull
            if self.free_disk_gb() < self.settings.min_free_disk_gb:
                raise DiskFull
            manifest = self.store.create(brief)
            if manifest is None:  # the folder exists but holds no job, or one of another spelling
                raise BriefConflict
            self._queue.append(brief.job_id)
            self._changed.notify()
        logger.info("job accepted", extra={"job_id": brief.job_id, "frames": brief.total_frames})
        return manifest, False

    def _existing(self, brief: ProductionBrief) -> JobManifest:
        manifest = self.store.load(brief.job_id)
        # Compared through today's model, so that a worker update with new defaults is no conflict.
        if self.store.brief(brief.job_id).fingerprint() != brief.fingerprint():
            raise BriefConflict
        return manifest

    def cancel(self, job_id: str) -> JobManifest:
        with self._changed:
            manifest = self.store.load(job_id)
            if manifest.status.terminal:
                return manifest
            if job_id in self._active:
                self._active[job_id].set(Stop.CANCELLED)
                return manifest
            manifest = self._finish(job_id, JobStatus.CANCELLED)
            if job_id in self._queue:
                self._queue.remove(job_id)
            self._cancelled.pop(job_id, None)
            self.job_problems.pop(job_id, None)
            return manifest

    def snapshot(self) -> tuple[int, list[str]]:
        with self._changed:
            return len(self._queue), sorted(self._active)

    def free_disk_gb(self) -> float:
        return shutil.disk_usage(self.settings.workspace_root).free / 1e9

    def _disk_is_low(self) -> bool:
        try:
            return self.free_disk_gb() < self.settings.min_free_disk_gb
        except OSError:
            return True

    # --- worker side ----------------------------------------------------------------------------

    def _loop(self, first: bool) -> None:
        if first:  # in the render thread, so that the test picture and a job never share the GPU
            try:
                self.diagnostics.run(self._stopping)
            except Exception as error:
                logger.exception("diagnostics failed")
                self.diagnostics.problems.append(f"the start-up check did not finish: {error}")
        while True:
            with self._changed:
                # On a full disk jobs wait here; started, each of them would fail for good.
                while not self._stopping.is_set() and (not self._queue or self._disk_is_low()):
                    ill = first and not self._queue and self.diagnostics.voice.state == "unavailable"
                    if not self._changed.wait(_RETRY_S if self._queue else _VOICE_RETRY_S if ill else None) and ill:
                        break
                if self._stopping.is_set():
                    return
                job_id = None
                if self._queue and not self._disk_is_low():
                    job_id = self._queue.popleft()
                    signal = self._active[job_id] = self._cancelled.pop(job_id, None) or StopSignal()
                    self.job_problems.pop(job_id, None)
            if job_id is None:
                self._try_voice_again()
                continue
            problem, again = None, False
            try:
                self._process(job_id, signal)
            except OSError as error:  # the disk is full, or not even its failure could be written
                problem, again = f"its files cannot be written: {error}", True
                logger.exception("job files could not be written, trying again", extra={"job_id": job_id})
            except JobNotFound:
                logger.warning("job folder is gone", extra={"job_id": job_id})
            except Exception as error:  # nothing a job does may end this thread
                problem = str(error)
                logger.exception("job given up", extra={"job_id": job_id})
            with self._changed:
                del self._active[job_id]
                if problem:
                    self.job_problems[job_id] = problem
                if again:
                    self._queue.append(job_id)
                    if signal.reason is Stop.CANCELLED:
                        self._cancelled[job_id] = signal
                    if not self._stopping.is_set():
                        self._changed.wait(_RETRY_S)

    def _try_voice_again(self) -> None:
        try:
            self.diagnostics.check_voice(self._stopping)
        except Exception:
            logger.exception("the check of the voice failed")

    def _process(self, job_id: str, stop: StopSignal) -> None:
        manifest = self.store.load(job_id)
        if manifest.status is not JobStatus.QUEUED:
            manifest = self.store.update(job_id, self._note_interruption)
        if manifest.status.terminal:
            return
        logger.info("job started", extra={"job_id": job_id})
        log = JobLog(self.store.job_dir(job_id) / "worker.log")
        try:
            self._produce(job_id, log, stop)
        except JobCancelled:
            self._finish(job_id, JobStatus.CANCELLED, log=log)
        except WorkerStopping:
            log.write("worker", "the worker is shutting down; the job continues after the next start")
            self.store.update(job_id, lambda m: setattr(m, "status", JobStatus.QUEUED))
        except JobError as error:
            self._finish(job_id, JobStatus.FAILED, log=log, code=error.code, message=error.message)
        except Exception as error:
            if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT):
                raise  # not the fault of the job: it goes on once there is space, a limited number of times
            logger.exception("job failed unexpectedly", extra={"job_id": job_id})
            text = f"{type(error).__name__}: {error}"
            self._finish(job_id, JobStatus.FAILED, log=log, code="internal_error", message=text)

    def _produce(self, job_id: str, log: JobLog, stop: StopSignal) -> None:
        job_dir = self.store.job_dir(job_id)
        self._enter(job_id, JobStatus.VALIDATING, log, stop)
        try:
            brief = self.store.brief(job_id)
        except CorruptJob as error:
            raise JobError("brief_unreadable", str(error)) from error
        timeline = mixed = None
        if brief.audio:  # the whole sound first: picture and captions follow it, and its faults show early
            timeline, audio = film.prepare(self.settings, brief, self._fonts[1], job_dir, log, stop)
            if audio.voice_model:
                self.diagnostics.voice_worked(audio.voice_model)
            brief = film.as_timed(brief, timeline)
            self._note_audio(job_id, audio, brief.total_frames)
            for text in timeline.warnings:
                self._warn(job_id, log, text)
            mixed = film.mix(self.settings, job_dir, log, stop)
            film.rehearse(job_dir, timeline, mixed)
        cues = timeline.cues if timeline else build_cues(brief, self._fonts[1])
        write_atomic(job_dir / "exports" / "captions.srt", to_srt(cues))
        speed = slowest_reading_speed(cues)
        if speed > MAX_READING_SPEED and not (
            timeline and brief.narrated
        ):  # else the voice sets the speed, and is heard
            self._warn(job_id, log, f"captions ask for up to {speed:.0f} characters per second; shorten the text")
        for number, scene in enumerate(brief.scenes):
            if isinstance(scene, TakeawayScene) and scene.params.caveat:
                # It comes last and stays to the end of the scene, see scenes/templates/takeaway.py.
                seconds = scene.duration_seconds * (0.88 - 0.10 * len(scene.params.points))
                if timeline and timeline.scenes[number].arrivals:
                    seconds = scene.duration_seconds - timeline.scenes[number].arrivals[-1]
                if len(scene.params.caveat) / seconds > MAX_READING_SPEED:
                    self._warn(job_id, log, f"a caveat is on screen for only {seconds:.1f} s; make its scene longer")

        self._enter(job_id, JobStatus.RENDERING, log, stop)
        info = self.renderer.render(
            brief, job_dir, log, stop, self._progress_writer(job_id, brief.total_frames),
            lambda text: self._warn(job_id, log, text), timeline,
        )  # fmt: skip
        if info.device == "gpu":
            self.diagnostics.gpu_worked(info.renderer)
        frames_dir = self.store.root / info.frames_dir
        self.store.update(job_id, lambda m: setattr(m, "render", info))
        shutil.copyfile(
            frames_dir / f"frame_{thumbnail_frame(brief, timeline):05d}.png", job_dir / "exports" / "thumbnail.png"
        )

        self._enter(job_id, JobStatus.ENCODING, log, stop)
        sound = speech.folder(job_dir) / "mix.wav" if mixed else None
        video = encode(self.settings, brief, job_dir, frames_dir, cues, log, stop, sound)

        self._enter(job_id, JobStatus.QC, log, stop)
        report = inspect(
            self.settings, brief, video, job_dir, log, stop, (timeline, mixed) if timeline and mixed else None
        )
        write_atomic(job_dir / "qc.json", report.model_dump_json(indent=2) + "\n")
        self.store.update(job_id, lambda m: setattr(m, "qc_passed", report.passed))
        if timeline and mixed:
            about = mixed.music or {}
            measured = {"lufs": report.lufs, "true_peak_dbtp": report.true_peak_dbtp}
            measured |= {"music_key": about.get("key"), "music_bpm": about.get("bpm")}
            self._note_audio(job_id, audio.model_copy(update=measured), brief.total_frames)
            for text in report.warnings:
                self._warn(job_id, log, text)
        if not report.passed:
            failed = "; ".join(f"{c.name}: {c.actual} instead of {c.expected}" for c in report.checks if not c.passed)
            raise JobError("qc_failed", failed)
        if stop.reason is Stop.CANCELLED:
            raise JobCancelled
        self._finish(job_id, JobStatus.SUCCEEDED, log=log)

    # --- manifest changes -----------------------------------------------------------------------

    def _enter(self, job_id: str, status: JobStatus, log: JobLog, stop: StopSignal) -> None:
        if stop.is_set():
            raise JobCancelled if stop.reason is Stop.CANCELLED else WorkerStopping
        log.write("worker", f"--- {status} ---")

        def change(manifest: JobManifest) -> None:
            manifest.status = status
            manifest.started_at = manifest.started_at or utcnow()
            manifest.worker_version = __version__  # an update may have interrupted the job

        self.store.update(job_id, change)

    def _note_audio(self, job_id: str, audio: AudioInfo, frames: int) -> None:
        def change(manifest: JobManifest) -> None:
            manifest.audio = audio
            manifest.progress.frames_total = frames  # a scene may have become shorter or longer

        self.store.update(job_id, change)

    def _progress_writer(self, job_id: str, total: int):
        last = 0.0

        def write(done: int) -> None:
            nonlocal last
            if done < total and time.monotonic() - last < _MANIFEST_INTERVAL_S:
                return
            last = time.monotonic()
            progress = Progress(frames_done=done, frames_total=total, percent=round(100 * done / total, 1))
            self.store.update(job_id, lambda m: setattr(m, "progress", progress))

        return write

    def _warn(self, job_id: str, log: JobLog, text: str) -> None:
        logger.warning(text, extra={"job_id": job_id})
        log.write("worker", f"WARNING {text}")

        def change(manifest: JobManifest) -> None:
            if text not in manifest.warnings:
                manifest.warnings.append(text)

        self.store.update(job_id, change)

    def _finish(
        self, job_id: str, status: JobStatus, *, log: JobLog | None = None, code: str = "", message: str = ""
    ) -> JobManifest:
        if log:
            log.write("worker", f"--- {status} {code} {message}".rstrip())
        artifacts = self._artifacts(job_id)

        def change(manifest: JobManifest) -> None:
            manifest.status = status
            manifest.artifacts = artifacts
            if status is JobStatus.FAILED:
                manifest.error = ErrorInfo(code=code, message=message[:2000], log=self._log_path(job_id))

        manifest = self.store.update(job_id, change)
        logger.info("job finished", extra={"job_id": job_id, "status": status, "code": code or None})
        return manifest

    def _artifacts(self, job_id: str) -> list[Artifact]:
        folder = self.store.job_dir(job_id)
        return [
            Artifact(
                kind=kind,  # type: ignore[arg-type]
                path=self.store.relative(folder / name),
                size_bytes=(folder / name).stat().st_size,
                sha256=sha256_file(folder / name),
                media_type=media_type,
            )
            for kind, name, media_type in _ARTIFACTS
            if (folder / name).is_file()
        ]

    def _log_path(self, job_id: str) -> str:
        return self.store.relative(Path(self.store.job_dir(job_id)) / "worker.log")


def thumbnail_frame(brief: ProductionBrief, timeline: Timeline | None = None) -> int:
    """The middle of a scene, where nothing fades: of the first with both waves and their sum, else of the longest."""
    ranges = brief.scene_frames()
    for number, (scene, (first, last)) in enumerate(zip(brief.scenes, ranges, strict=True)):
        if scene.template == "resultant_wave":
            middle = first + (last - first) // 2
            join = timeline.scenes[number].join if timeline else None
            return min(max(middle, first + round((join[1] + 0.3) * brief.fps)), last - 1) if join else middle
    first, last = max(ranges, key=lambda span: span[1] - span[0])
    return first + (last - first) // 2
