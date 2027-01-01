"""Looks at the finished file the way a platform and a viewer would, and says what is wrong with it."""

from __future__ import annotations

import json
import struct
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction
from itertools import groupby
from pathlib import Path
from typing import IO, Any

import numpy as np

from .config import Settings
from .encode import AUDIO_RATE
from .errors import JobError
from .models import ProductionBrief, QcCheck, QcReport
from .procs import JobLog, StopSignal, child_env, run
from .render import raise_if_stopped
from .sound import check, dsp, speech
from .sound.film import loudness_of
from .sound.records import Mix, Timeline
from .store import utcnow

THUMB_W, THUMB_H = 108, 192  # a tenth of the canvas in scenes/lib/style.py
# Burned-in captions are there on an empty picture too, so their rows do not count.
CAPTION_ROWS = (1090 // 10, 1260 // 10)
# Between the brightest and the darkest spot of a small grey copy. The bare paper with its lines has up to 16, texts and
# curves about 200. Ink on paper gets faint early in a fade: at 40, some changes of scene took longer than MAX_BLANK_S.
BLANK_CONTRAST = 24
# Blender 5.2 can lose a frame on NVIDIA cards without an error (its issue 168596), which leaves plain black.
LOST_LUMA = 10
MIN_CHANGE = 16  # the encoder alone makes up to 5 out of a frozen picture, slow waves over 100
MAX_BLANK_S = 0.25  # scenes fade through the backdrop, which takes a few frames
MIN_BYTES_PER_SECOND = 2_000
_PROBE_TIMEOUT_S = 120


@dataclass(frozen=True, slots=True)
class Pictures:
    """What decoding every frame showed."""

    count: int
    change: int  # largest difference of a spot to the first picture
    lost: int
    longest_blank: int
    first_blank: bool
    last_blank: bool


class Checks:
    def __init__(self) -> None:
        self.items: list[QcCheck] = []

    def equal(self, name: str, actual: Any, expected: Any) -> None:
        self.add(name, actual == expected, expected, actual)

    def near(self, name: str, actual: float, expected: float, tolerance: float) -> None:
        self.add(name, abs(actual - expected) <= tolerance, f"{expected:.3f} +/- {tolerance:.3f}", f"{actual:.3f}")

    def add(self, name: str, passed: bool, expected: Any, actual: Any) -> None:
        self.items.append(QcCheck(name=name, passed=passed, expected=str(expected), actual=str(actual)))


def inspect(
    settings: Settings, brief: ProductionBrief, video: Path, scratch: Path, log: JobLog, stop: StopSignal,
    sound: tuple[Timeline, Mix] | None = None,
) -> QcReport:  # fmt: skip
    checks, heard = Checks(), {}
    size = video.stat().st_size if video.is_file() else 0
    minimum = int(brief.duration_seconds * MIN_BYTES_PER_SECOND)
    checks.add("file_size", size >= minimum, f">= {minimum} bytes", f"{size} bytes")
    if size:
        _check_streams(checks, brief, _probe(settings, video))
        boxes = list(_boxes(video))
        top = [name for depth, name in boxes if depth == 0]
        checks.equal("index_at_start", [n for n in top if n in ("moov", "mdat")], ["moov", "mdat"])
        checks.equal("edit_lists", sum(name == "elst" for _, name in boxes), 0)
        _check_pictures(checks, brief, _look(settings, video, scratch, log, stop))
        if sound:
            heard = _listen(checks, settings, video, scratch, sound, log, stop)
    return QcReport(
        job_id=brief.job_id, passed=all(c.passed for c in checks.items), checked_at=utcnow(), checks=checks.items,
        **heard,
    )  # fmt: skip


def _listen(
    checks: Checks, settings: Settings, video: Path, job_dir: Path, sound: tuple[Timeline, Mix], log: JobLog,
    stop: StopSignal,
) -> dict[str, Any]:  # fmt: skip
    decoded = job_dir / "qc.f32"
    try:
        lufs, true_peak = loudness_of(settings, video, decoded, log, stop)
        film = np.fromfile(decoded, "<f4").reshape(-1, 2).astype(np.float64)
    finally:
        decoded.unlink(missing_ok=True)
    heard = check.listen(*sound, film, dsp.read_wav(speech.folder(job_dir) / "voice.wav"), lufs, true_peak)
    for name, passed, expected, actual in heard.checks:
        checks.add(name, passed, expected, actual)
    if true_peak <= dsp.SILENCE_DB:  # there is nothing to measure
        return {"warnings": heard.warnings}
    return {"warnings": heard.warnings, "lufs": lufs, "true_peak_dbtp": true_peak}


def _probe(settings: Settings, video: Path) -> dict[str, Any]:
    argv = [
        settings.ffprobe_bin, "-v", "error", "-count_packets", "-show_streams", "-show_format", "-of", "json", str(video),
    ]  # fmt: skip
    try:
        result = subprocess.run(
            argv, capture_output=True, timeout=_PROBE_TIMEOUT_S, env=child_env(), stdin=subprocess.DEVNULL, check=True
        )
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError) as error:
        raise JobError("qc_unreadable", f"ffprobe cannot read the finished file: {error}") from error


def _check_streams(checks: Checks, brief: ProductionBrief, probe: dict[str, Any]) -> None:
    streams = {s["codec_type"]: s for s in reversed(probe.get("streams", []))}
    video, audio = streams.get("video", {}), streams.get("audio", {})
    seconds, frame = brief.total_frames / brief.fps, 1 / brief.fps
    checks.equal("streams", sorted(s["codec_type"] for s in probe.get("streams", [])), ["audio", "video"])
    checks.equal("video_codec", video.get("codec_name"), "h264")
    checks.equal("pixel_format", video.get("pix_fmt"), "yuv420p")
    checks.equal("dimensions", (video.get("width"), video.get("height")), brief.resolution)
    checks.equal("pixel_aspect", video.get("sample_aspect_ratio"), "1:1")
    checks.equal("frame_rate", _fraction(video.get("avg_frame_rate")), Fraction(brief.fps))
    checks.equal("frame_count", int(video.get("nb_read_packets", 0)), brief.total_frames)
    checks.equal(
        "colour_tags",
        tuple(video.get(k) for k in ("color_range", "color_space", "color_primaries", "color_transfer")),
        ("tv", "bt709", "bt709", "bt709"),
    )
    checks.near("video_seconds", float(video.get("duration", 0)), seconds, frame)
    checks.near("file_seconds", float(probe.get("format", {}).get("duration", 0)), seconds, max(frame, 0.05))
    checks.equal("audio_codec", audio.get("codec_name"), "aac")
    checks.equal("audio_rate", int(audio.get("sample_rate", 0)), AUDIO_RATE)
    checks.near("audio_seconds", float(audio.get("duration", 0)), seconds, max(frame, 0.05))


def _fraction(text: str | None) -> Fraction | None:
    try:
        return Fraction(text or "")
    except (ValueError, ZeroDivisionError):
        return None


def _boxes(video: Path) -> Iterator[tuple[int, str]]:
    """Depth and name of the MP4 boxes that say how a player gets into the file."""

    def walk(handle: IO[bytes], end: int, depth: int) -> Iterator[tuple[int, str]]:
        while (start := handle.tell()) + 8 <= end:
            size, kind = struct.unpack(">I4s", handle.read(8))
            if size == 1:
                size = int.from_bytes(handle.read(8))
            elif size == 0:
                size = end - start
            if size < 8 or start + size > end:
                raise JobError("qc_unreadable", f"the finished file has a damaged box at byte {start}")
            yield depth, kind.decode("latin-1")
            if kind in (b"moov", b"trak", b"edts"):
                yield from walk(handle, start + size, depth + 1)
            handle.seek(start + size)

    with video.open("rb") as handle:
        yield from walk(handle, video.stat().st_size, 0)


def _look(settings: Settings, video: Path, scratch: Path, log: JobLog, stop: StopSignal) -> Pictures:
    """Decode the whole film into tiny grey pictures; a damaged stream already fails here."""
    grey = scratch / "qc.gray"
    try:
        finished = run(
            [
                settings.ffmpeg_bin, "-nostdin", "-hide_banner", "-y", "-loglevel", "error", "-xerror",
                "-i", str(video), "-map", "0:v:0", "-fps_mode", "passthrough",
                "-vf", f"scale={THUMB_W}:{THUMB_H}:flags=area:out_range=pc,format=gray", "-f", "rawvideo", str(grey),
            ],
            log=log, source="qc", timeout_s=settings.encode_timeout_s, stop=stop,
        )  # fmt: skip
        raise_if_stopped(finished)
        if not finished.ok:
            raise JobError("qc_unreadable", f"the finished file does not decode: {finished.describe()}")
        return summarize(grey.read_bytes())
    finally:
        grey.unlink(missing_ok=True)


def summarize(grey: bytes) -> Pictures:
    size = THUMB_W * THUMB_H
    above, below = (row * THUMB_W for row in CAPTION_ROWS)
    frames = [grey[i : i + above] + grey[i + below : i + size] for i in range(0, len(grey) - size + 1, size)]
    blank = [max(frame) - min(frame) < BLANK_CONTRAST for frame in frames]
    # Growing gaps: samples at equal ones can all fall on the same moment of a steady wave.
    samples = [frames[len(frames) * i * i // 625] for i in range(25)] if frames else []
    return Pictures(
        count=len(frames),
        change=max((_difference(frames[0], frame) for frame in samples), default=0),
        lost=sum(max(frame) < LOST_LUMA for frame in frames),
        longest_blank=max((len(list(run_)) for is_blank, run_ in groupby(blank) if is_blank), default=0),
        first_blank=bool(blank) and blank[0],
        last_blank=bool(blank) and blank[-1],
    )


def _difference(a: bytes, b: bytes) -> int:
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def _check_pictures(checks: Checks, brief: ProductionBrief, pictures: Pictures) -> None:
    allowed = round(MAX_BLANK_S * brief.fps)
    checks.equal("decoded_frames", pictures.count, brief.total_frames)
    if not brief.motionless:
        checks.add("not_frozen", pictures.change > MIN_CHANGE, f"> {MIN_CHANGE} grey levels", pictures.change)
    checks.equal("lost_frames", pictures.lost, 0)
    checks.add("no_blank_stretch", pictures.longest_blank <= allowed, f"<= {allowed} frames", pictures.longest_blank)
    checks.equal("first_and_last_picture", (pictures.first_blank, pictures.last_blank), (False, False))
