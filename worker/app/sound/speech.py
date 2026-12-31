"""The worker's side of the voice: what is to be said, who says it, and what is already said."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from ..captions import sentence_blocks
from ..config import Settings
from ..errors import JobError
from ..fonts import Font, plain
from ..models import ProductionBrief
from ..procs import Finished, JobLog, Stop, StopSignal, run
from ..render import cpu_threads, raise_if_stopped
from ..store import sha256_file, write_atomic
from .records import SceneText, SentenceText, Speech, SpeechRequest
from .timeline import shapes
from .words import Unspeakable, sentences, speak

VOICES = {"narrator": "af_heart"}
STALL_S = 300.0  # a scene takes seconds
CHECK_TIMEOUT_S = 300.0
_ATTEMPTS = 2
_PACKAGE = Path(__file__).resolve().parents[2]


def texts(brief: ProductionBrief, font: Font) -> list[SceneText]:
    """What the voice says in each scene, with the captions that belong to it. Raises Unspeakable."""
    if not brief.narrated:
        return []
    found = []
    for number, (scene, shape) in enumerate(zip(brief.scenes, shapes(brief), strict=True), 1):
        if not scene.narration:
            continue
        said = []
        for sentence in sentences(scene.narration):
            try:
                words = speak(sentence, brief.audio.hints)
            except Unspeakable as error:
                raise Unspeakable(f"scene {number}: {error}") from None
            blocks = sentence_blocks(sentence, font)
            said.append(
                SentenceText(
                    caption=plain(sentence), words=[(w.text, w.source, w.letter) for w in words],
                    marks=_marks(plain(sentence), blocks, [w.source for w in words]), captions=blocks,
                )
            )  # fmt: skip
        found.append(SceneText(scene=number, shape=shape, sentences=said))
    return found


def _marks(caption: str, blocks: list[tuple[str, ...]], sources: list[int]) -> list[int]:
    """The spoken word with which each caption starts."""
    ends, letters = [], 0
    for word in caption.split():
        letters += len(word)
        ends.append(letters)
    marks, before = [], 0
    for block in blocks:
        word = next(i for i, end in enumerate(ends) if end > before)  # of the caption, that holds its first letter
        marks.append(next((i for i, source in enumerate(sources) if source >= word), len(sources) - 1))
        before += sum(len(part) for line in block for part in line.split())
    return marks


def folder(job_dir: Path) -> Path:
    return job_dir / "audio"


def perform(settings: Settings, request: SpeechRequest, job_dir: Path, log: JobLog, stop: StopSignal) -> Speech:
    """Speaks the film, or finds that this was done before the last restart."""
    out = folder(job_dir)
    out.mkdir(exist_ok=True)
    text = request.model_dump_json(indent=1) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()
    if speech := _finished(out, digest):
        log.write("worker", "the narration is already spoken")
        return speech
    write_atomic(out / "request.json", text)
    for attempt in range(1, _ATTEMPTS + 1):
        finished = _run(
            settings, [str(out / "request.json"), str(out)], log, stop, settings.speech_timeout_s, min(STALL_S, settings.speech_timeout_s)
        )  # fmt: skip
        raise_if_stopped(finished)
        if finished.stopped in (Stop.TIMEOUT, Stop.STALLED):
            raise JobError("voice_timeout", f"the voice did not finish within {settings.speech_timeout_s:g} s")
        if finished.ok and (speech := _finished(out, digest)):
            return speech
        log.write("worker", f"attempt {attempt} to speak failed: {_cause(finished)}")
    raise JobError("voice_failed", f"the narration could not be spoken: {_cause(finished)}")


def _finished(out: Path, digest: str) -> Speech | None:
    try:
        speech = Speech.model_validate_json((out / "speech.json").read_bytes())
        if speech.request_sha256 != digest:
            return None
        whole = all(sha256_file(out / clip.file) == clip.sha256 for scene in speech.scenes for clip in scene.clips)
        return speech if whole else None
    except (OSError, ValidationError):
        return None


def check(settings: Settings, log: JobLog, stop: StopSignal) -> tuple[str | None, str | None]:
    """Name of the voice, and what is wrong with it."""
    found: dict[str, str] = {}

    def on_line(line: str) -> bool:
        if line.startswith("VOICE "):
            found.update(json.loads(line.removeprefix("VOICE ")))
        return True

    try:
        finished = _run(settings, ["--check"], log, stop, CHECK_TIMEOUT_S, None, on_line)
    except OSError as error:
        return None, str(error)
    model = found.get("model")
    return model, None if finished.ok and model else _cause(finished)


def _run(settings: Settings, arguments: list[str], log: JobLog, stop: StopSignal, timeout_s: float, stall_s: float | None, on_line=None) -> Finished:  # fmt: skip
    program = settings.narrator or (sys.executable, "-m", "app.sound.narrator")
    return run(
        [*program, *arguments], log=log, source="voice", timeout_s=timeout_s, stall_timeout_s=stall_s, stop=stop,
        on_line=on_line or (lambda line: line.startswith("SPOKEN ")), cwd=_PACKAGE,
        env={"VOICE_DIR": str(settings.voice_dir), "VOICE_THREADS": str(cpu_threads()), "OMP_NUM_THREADS": "1"},
    )  # fmt: skip


def _cause(finished: Finished) -> str:
    last = next((line.strip() for line in reversed(finished.tail) if line.strip()), "no output")
    return f"{finished.describe()}: {last[:300]}"
