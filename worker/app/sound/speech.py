"""The worker's side of the voice: what is to be said, who says it, and what is already said."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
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

logger = logging.getLogger("speech")

VOICES = {"narrator": "af_heart"}
_STALL_SHARE = 0.25  # of the whole time that the voice gets; a passage takes seconds
CHECK_TIMEOUT_S = 300.0
_ATTEMPTS = 2
_DISK_IS_FULL = "No space left on device", "Disk quota exceeded"
_PACKAGE = Path(__file__).resolve().parents[2]


def texts(brief: ProductionBrief, font: Font, doubts: list[str] | None = None) -> list[SceneText]:
    """What the voice says in each scene, with the captions that belong to it. Raises Unspeakable. `doubts` takes what may
    sound wrong."""
    if not brief.narrated:
        return []
    found = []
    for number, (scene, shape) in enumerate(zip(brief.scenes, shapes(brief), strict=True), 1):
        if not scene.narration:
            continue
        said, unsure = [], []
        for sentence in sentences(scene.narration):
            try:
                words = speak(sentence, brief.audio.hints, unsure)
            except Unspeakable as error:
                raise Unspeakable(f"scene {number}: {error}") from None
            except Exception:  # a text must never be an error of the server
                logger.exception("a text breaks the rules for reading it")
                raise Unspeakable(f"scene {number}: {sentence[:60]}") from None
            blocks = sentence_blocks(sentence, font, glue=True)
            said.append(
                SentenceText(
                    caption=plain(sentence), words=[(w.text, w.source, w.letter) for w in words],
                    marks=_marks(plain(sentence), blocks, [w.source for w in words]), captions=blocks,
                )
            )  # fmt: skip
        found.append(SceneText(scene=number, shape=shape, sentences=said))
        if doubts is not None:
            hint = "if that is wrong, add the word to audio.pronunciations"
            doubts += [f"scene {number}: {doubt}; {hint}" for doubt in dict.fromkeys(unsure)]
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
    limit = settings.speech_timeout_s
    for attempt in range(1, _ATTEMPTS + 1):
        finished = _run(
            settings, [str(out / "request.json"), str(out)], log, stop, limit, _STALL_SHARE * limit
        )  # fmt: skip
        raise_if_stopped(finished)
        if finished.stopped is Stop.TIMEOUT:
            raise JobError("voice_timeout", f"the voice did not finish within {limit:g} s (SPEECH_TIMEOUT_SECONDS)")
        if finished.stopped is Stop.STALLED:
            text = f"the voice said nothing new for {_STALL_SHARE * limit:g} s, a quarter of SPEECH_TIMEOUT_SECONDS"
            raise JobError("voice_timeout", text)
        raise_if_disk_is_full(finished)
        if finished.ok and (speech := _finished(out, digest)):
            return speech
        log.write("worker", f"attempt {attempt} to speak failed: {_cause(finished)}")
    raise JobError("voice_failed", f"the narration could not be spoken: {_cause(finished)}")


def raise_if_disk_is_full(finished: Finished) -> None:
    """Not the fault of the job: the worker lets it wait for space."""
    if not finished.ok and any(text in line for line in finished.tail for text in _DISK_IS_FULL):
        raise OSError(errno.ENOSPC, "no space left for the sound")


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
