"""Speaks the narration of a film. Runs as a program of its own, so that a fault in it cannot take the worker along.

    python -m app.sound.narrator REQUEST FOLDER    speaks every sentence into FOLDER and writes speech.json last
    python -m app.sound.narrator --check           speaks one word and names the voice

The voice is Kokoro-82M, which runs on the processor and needs no network.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from . import dsp
from .phonemes import Espeak, phonemes
from .records import RATE, Clip, SceneText, Speech, SpeechRequest, SpokenScene
from .timeline import FASTEST, arrange, speed_for
from .words import Word, speak

VOICE = "af_heart"
MODEL_FILE, VOICES_FILE = "kokoro-v1.0.onnx", "voices.npz"
MODEL_RATE = 24_000
# The model takes 510 sound letters at once and gets hasty long before that.
_MOST_LETTERS = 380
_BELOW_DB, _KEEP_BEFORE, _KEEP_AFTER = -42.0, 0.03, 0.06  # what counts as silence around a sentence, and what stays
_LETTERS_PER_SECOND = (4.0, 30.0)  # outside of this the model has stumbled
_TOO_FEW_TO_JUDGE = 10  # letters; "Why?" may take its time
_BREATH = 0.10  # between the parts of a sentence that is too long for one


class Faulty(RuntimeError):
    """The voice made something that is no speech."""


class Narrator:
    def __init__(self, folder: Path, threads: int) -> None:
        # Official builds report to Microsoft unless this is set before they load, see Privacy.md in the package.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import espeakng_loader
        import onnxruntime
        from kokoro_onnx import Kokoro

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        session = onnxruntime.InferenceSession(
            str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"]
        )  # fmt: skip
        self._kokoro = Kokoro.from_session(session, str(folder / VOICES_FILE))
        if not self._kokoro.has_timings:
            raise Faulty("this model does not say when it speaks which sound")
        self._espeak = Espeak(espeakng_loader.get_library_path(), espeakng_loader.get_data_path())

    def scene(
        self, text: SceneText, on_progress: Callable[[], None] = lambda: None
    ) -> tuple[float, list[tuple[np.ndarray, list[float]]]]:
        """The speed and, for every sentence, its sound and the seconds at which its captions start."""
        self._on_progress = on_progress
        speed, clips = 1.0, self._say(text, 1.0)
        for _ in range(3):  # the length does not follow the speed exactly
            faster = speed_for(text.shape, [len(clip) / RATE for clip, _ in clips])
            if faster == 1 or speed == FASTEST:
                break
            speed = min(speed * faster + 0.004, FASTEST)
            clips = self._say(text, speed)
        return speed, clips

    def _say(self, text: SceneText, speed: float) -> list[tuple[np.ndarray, list[float]]]:
        """Sentences that follow each other are spoken in one breath, because that gives them their melody."""
        said, group, letters = [], [], 0
        for sentence in text.sentences:
            sounds, starts = phonemes([Word(*word) for word in sentence.words], self._espeak)
            marks = [starts[mark] for mark in sentence.marks]
            if group and letters + len(sounds) > _MOST_LETTERS:
                said += self._breath(group, speed)
                group, letters = [], 0
            if len(sounds) > _MOST_LETTERS:
                said.append(self._long(sounds, marks, speed))
                continue
            group.append((sounds, marks))
            letters += len(sounds) + 1
        return said + (self._breath(group, speed) if group else [])

    def _long(self, sounds: str, marks: list[int], speed: float) -> tuple[np.ndarray, list[float]]:
        """One sentence in several breaths, for example a row of large numbers."""
        sound, times = np.zeros(0), []
        for begin, part in parts(sounds):
            inside = [mark - begin for mark in marks if begin <= mark < begin + len(part) + 1]
            clip, starts = self._breath([(part, inside)], speed)[0]
            if len(sound):
                sound = np.concatenate([sound, np.zeros(round(_BREATH * RATE))])
            times += [len(sound) / RATE + start for start in starts]
            sound = np.concatenate([sound, clip])
        return sound, times

    def _breath(self, group: Sequence[tuple[str, list[int]]], speed: float) -> list[tuple[np.ndarray, list[float]]]:
        line = " ".join(sounds for sounds, _ in group)
        audio, _, timings = self._kokoro.create_timed(
            line, VOICE, speed, is_phonemes=True, trim=False, sentence_pause=0.0, clause_pause=0.0
        )
        self._on_progress()
        known = [letter in self._kokoro.tokenizer.vocab for letter in line]
        if len(timings) != sum(known):
            raise Faulty(f"{len(timings)} times for {sum(known)} sounds")
        place = np.cumsum([0, *known])  # of a letter among the timings
        sound = dsp.double_rate(np.asarray(audio, np.float64))
        if not np.isfinite(sound).all() or dsp.levels(sound).max() < -45:
            raise Faulty("the voice is silent")
        rate = len(line) / max(len(_trim(sound)[0]) / RATE, 1e-3)
        slowest = _LETTERS_PER_SECOND[0] if len(line) > _TOO_FEW_TO_JUDGE else 1.0
        if not slowest < rate < _LETTERS_PER_SECOND[1]:
            raise Faulty(f"{rate:.1f} sounds per second in: {line[:60]}")

        begins, at = [], 0
        for sounds, _ in group:
            begins.append(at)
            at += len(sounds) + 1
        cuts = [0]
        for begin in begins[1:]:  # between the full stop and the first sound of the next sentence
            before, after = timings[place[begin - 2]].start, timings[min(place[begin], len(timings) - 1)].end
            cuts.append(_quietest(sound, before, after))
        cuts.append(len(sound))

        clips = []
        for (_, marks), begin, first, last in zip(group, begins, cuts[:-1], cuts[1:], strict=True):
            clip, skipped = _trim(sound[first:last])
            starts = [timings[min(place[begin + mark], len(timings) - 1)].start for mark in marks]
            inside = [min(max(start - first / RATE - skipped, 0.0), len(clip) / RATE) for start in starts]
            clips.append((clip, [0.0 if mark == 0 else at for mark, at in zip(marks, inside, strict=True)]))
        return clips


def parts(sounds: str, most: int = _MOST_LETTERS) -> list[tuple[int, str]]:
    """Pieces of a line with the place where each starts: cut behind a comma if there is one in the second half of what
    fits, else between two words."""
    found, begin = [], 0
    while len(sounds) - begin > most:
        piece = sounds[begin : begin + most]
        cut = max(piece.rfind(f"{mark} ") + 1 for mark in ",;:—")
        if cut < most // 2:
            cut = piece.rfind(" ")
        if cut <= 0:
            cut = most
        found.append((begin, sounds[begin : begin + cut]))
        begin += cut + (sounds[begin + cut : begin + cut + 1] == " ")
    return [*found, (begin, sounds[begin:])]


def _quietest(sound: np.ndarray, begin: float, end: float) -> int:
    """The middle of the quietest 50 ms between two moments."""
    first = max(int(begin * RATE), 0)
    level = dsp.smooth(dsp.levels(sound[first : int(end * RATE) + 1], 5.0), 9)
    return first + int((np.argmin(level) + 0.5) * 0.005 * RATE) if len(level) else first


def _trim(sound: np.ndarray) -> tuple[np.ndarray, float]:
    """Without the silence around it, and the seconds that are gone at its start."""
    level = dsp.levels(sound)
    loud = np.flatnonzero(level > level.max() + _BELOW_DB)
    first = max(int((loud[0] * 0.01 - _KEEP_BEFORE) * RATE), 0)
    last = min(int(((loud[-1] + 1) * 0.01 + _KEEP_AFTER) * RATE), len(sound))
    return dsp.edges(sound[first:last], 0.012, 0.030), first / RATE


def describe() -> str:
    return f"Kokoro-82M v1.0, voice {VOICE}, kokoro-onnx {importlib.metadata.version('kokoro-onnx')}"


def main(arguments: Sequence[str]) -> int:
    folder, threads = Path(os.environ["VOICE_DIR"]), int(os.environ.get("VOICE_THREADS") or 4)
    if arguments == ["--check"]:
        narrator = Narrator(folder, threads)
        words = [(word.text, word.source, word.letter) for word in speak("Ready.")]
        from .records import SentenceText, Shape

        text = SceneText(
            scene=1, shape=Shape(seconds=5, lead=0.1, first=True, final=True, tone=False, change=None, join=None),
            sentences=[SentenceText(caption="Ready.", words=words, marks=[0], captions=[("Ready.",)])],
        )  # fmt: skip
        _, [(clip, _)] = narrator.scene(text)
        print("VOICE " + json.dumps({"model": describe(), "seconds": round(len(clip) / RATE, 2)}), flush=True)
        return 0

    source, out = (Path(argument) for argument in arguments)
    raw = source.read_bytes()
    request = SpeechRequest.model_validate_json(raw)
    print(f"SPOKEN 0/{len(request.scenes)}", flush=True)
    narrator, scenes = Narrator(folder, threads), []
    for count, text in enumerate(request.scenes, 1):
        speed, said = narrator.scene(text, lambda count=count: print(f"SPOKEN a part of scene {count}", flush=True))
        clips = []
        for number, (clip, marks) in enumerate(said, 1):
            path = out / f"scene{text.scene:02d}_{number:02d}.wav"
            dsp.write_wav(path, clip * min(1.0, 0.98 / max(np.abs(clip).max(), 1e-9)))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            clips.append(Clip(file=path.name, sha256=digest, seconds=len(clip) / RATE, marks=marks))
        scenes.append(SpokenScene(scene=text.scene, speed=round(speed, 4), clips=clips))
        need = arrange(text.shape, [clip.seconds for clip in clips]).end
        print(f"SPOKEN {count}/{len(request.scenes)} speed {speed:.3f}, needs {need:.2f} s", flush=True)
    speech = Speech(request_sha256=hashlib.sha256(raw).hexdigest(), voice=describe(), scenes=scenes)
    part = out / "speech.json.part"
    part.write_text(speech.model_dump_json(indent=1) + "\n")
    part.replace(out / "speech.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
