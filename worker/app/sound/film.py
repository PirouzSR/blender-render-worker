"""The sound of a film from the worker's side: fixes the times and has everything mixed before the first picture, so that
a fault in the sound costs seconds and not a render."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from pydantic import ValidationError

from ..captions import build_cues
from ..config import Settings
from ..errors import JobError
from ..fonts import Font
from ..models import AudioInfo, ProductionBrief, SceneSound
from ..procs import JobLog, StopSignal, run
from ..render import raise_if_stopped
from ..store import sha256_file, write_atomic
from . import check, dsp, music, speech
from .records import Mix, SpeechRequest, Timeline
from .timeline import build

_MIX_TIMEOUT_S = 900.0  # it takes seconds


def prepare(
    settings: Settings, brief: ProductionBrief, font: Font, job_dir: Path, log: JobLog, stop: StopSignal
) -> tuple[Timeline, AudioInfo]:
    """Speaks the narration and fixes the time of everything. After a restart it finds both and changes nothing."""
    folder = speech.folder(job_dir)
    folder.mkdir(exist_ok=True)
    doubts: list[str] = []
    texts = speech.texts(brief, font, doubts)
    spoken = None
    if texts:
        request = SpeechRequest(voice=speech.VOICES[brief.audio.voice], scenes=texts)
        spoken = speech.perform(settings, request, job_dir, log, stop)
    spoken_sha = sha256_file(folder / "speech.json") if spoken else None
    timeline = _read(folder / "timeline.json", Timeline)
    if timeline is None or (timeline.brief_sha256, timeline.speech_sha256) != (brief.fingerprint(), spoken_sha):
        seed = music.seed_for(brief.job_id)
        mood = {"auto": music.mood_for(seed), "none": None}.get(brief.audio.music, brief.audio.music)
        timeline = build(brief, texts, spoken, build_cues(brief, font), spoken_sha, mood, seed)
        timeline.warnings[:0] = doubts
        write_atomic(folder / "timeline.json", timeline.model_dump_json(indent=1) + "\n")
    return timeline, _info(brief, timeline, spoken.voice if spoken else None)


def _read[Kept: (Timeline, Mix)](path: Path, kind: type[Kept]) -> Kept | None:
    try:
        return kind.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None


def as_timed(brief: ProductionBrief, timeline: Timeline) -> ProductionBrief:
    """The brief with the lengths that its scenes really have. For the picture this is just another brief."""
    scenes = [
        scene.model_copy(update={"duration_seconds": times.seconds})
        for scene, times in zip(brief.scenes, timeline.scenes, strict=True)
    ]
    timed = brief.model_copy(update={"scenes": scenes, "duration_seconds": timeline.seconds})
    if timed.scene_frames() != timeline.frames:
        raise JobError("internal_error", "picture and sound disagree about the length of the scenes")
    return timed


def _info(brief: ProductionBrief, timeline: Timeline, voice_model: str | None) -> AudioInfo:
    scenes = [
        SceneSound(
            scene=times.scene, asked_seconds=times.asked_seconds, seconds=round(times.seconds, 3),
            speech_start=round(times.sentences[0].start, 2) if times.sentences else None,
            speech_end=round(times.sentences[-1].end, 2) if times.sentences else None,
            speed=times.speed, spoken=" ".join(s.spoken for s in times.sentences) or None,
        )
        for times in timeline.scenes
    ]  # fmt: skip
    return AudioInfo(
        voice="narrator" if voice_model else "none", voice_model=voice_model, music=timeline.music,
        music_seed=timeline.music_seed if timeline.music else None, music_key=None, music_bpm=None,
        effects=brief.audio.effects, tones_hz=[times.tone.hz for times in timeline.scenes if times.tone],
        duration_seconds=round(timeline.seconds, 3), lufs=None, true_peak_dbtp=None, scenes=scenes,
    )  # fmt: skip


def mix(settings: Settings, job_dir: Path, log: JobLog, stop: StopSignal) -> Mix:
    folder = speech.folder(job_dir)
    digest = sha256_file(folder / "timeline.json")
    if done := _mixed(folder, digest):
        log.write("worker", "the sound is already mixed")
        return done
    finished = run(
        [sys.executable, "-m", "app.sound.mixer", str(folder)], log=log, source="mixer", timeout_s=_MIX_TIMEOUT_S,
        stop=stop, cwd=Path(__file__).resolve().parents[2],
    )  # fmt: skip
    raise_if_stopped(finished)
    speech.raise_if_disk_is_full(finished)
    done = _mixed(folder, digest) if finished.ok else None
    if done is None:
        cause = finished.tail[-1] if finished.tail else "no output"
        raise JobError("mix_failed", f"the sound could not be put together: {finished.describe()}: {cause[:300]}")
    return done


def rehearse(job_dir: Path, timeline: Timeline, mixed: Mix) -> None:
    """The checks of the finished film on the mix, before hours are spent on its pictures."""
    folder = speech.folder(job_dir)
    sound, voice = (dsp.read_wav(folder / name) for name in ("mix.wav", "voice.wav"))
    heard = check.listen(timeline, mixed, sound, voice, mixed.lufs, mixed.true_peak_dbtp)
    if failed := [f"{name}: {actual} instead of {expected}" for name, ok, expected, actual in heard.checks if not ok]:
        quiet = mixed.target_lufs is not None and mixed.lufs < mixed.target_lufs - check.LOUDNESS_ROOM
        advice = "; say more, or shorten the scenes in which hardly anybody speaks" if quiet else ""
        raise JobError("mix_failed", f"the sound does not pass its checks: {'; '.join(failed)}{advice}")


def _mixed(folder: Path, timeline_sha: str) -> Mix | None:
    found = _read(folder / "mix.json", Mix)
    if found is None or found.timeline_sha256 != timeline_sha:
        return None
    try:
        return found if all(sha256_file(folder / name) == sha for name, sha in found.files.items()) else None
    except OSError:
        return None


_LOUDNESS, _PEAK = re.compile(r"\bI:\s+(-?[\d.]+|-inf) LUFS"), re.compile(r"\bPeak:\s+(-?[\d.]+|-inf) dBFS")


def loudness_of(settings: Settings, video: Path, decoded: Path, log: JobLog, stop: StopSignal) -> tuple[float, float]:
    """Decodes the sound of the film as 32 bit numbers and lets FFmpeg measure loudness and true peak."""
    finished = run(
        [
            settings.ffmpeg_bin, "-nostdin", "-hide_banner", "-nostats", "-y", "-i", str(video), "-map", "0:a:0",
            "-af", "ebur128=peak=true:framelog=quiet", "-ac", "2", "-ar", "48000", "-f", "f32le", str(decoded),
        ],
        log=log, source="qc", timeout_s=settings.encode_timeout_s, stop=stop,
    )  # fmt: skip
    raise_if_stopped(finished)
    text = "\n".join(finished.tail)
    values = [pattern.findall(text) for pattern in (_LOUDNESS, _PEAK)]
    if not finished.ok or not all(values):
        raise JobError("qc_unreadable", f"the sound of the finished file cannot be measured: {finished.describe()}")
    lufs, peak = (max(float(found[-1]), dsp.SILENCE_DB) for found in values)  # FFmpeg says -inf for silence
    return lufs, peak
