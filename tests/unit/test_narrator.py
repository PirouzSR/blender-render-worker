"""What the voice program does around its model. The model is a stand-in; with VOICE_DIR set the real one speaks, too."""

import os
from pathlib import Path
from types import SimpleNamespace

import espeakng_loader
import numpy as np
import pytest

from app.models import ProductionBrief
from app.sound import speech
from app.sound.narrator import Faulty, Narrator, parts
from app.sound.phonemes import Espeak
from app.sound.records import RATE, SceneText

VOICE_DIR = os.environ.get("VOICE_DIR")


class Everything:
    def __contains__(self, letter) -> bool:
        return True


class Model:
    """Hums 15 letters per second, with silence around them as the real one leaves it."""

    has_timings = True
    tokenizer = SimpleNamespace(vocab=Everything())

    def __init__(self, letter_s: float = 1 / 15, silence_s: float = 0.35) -> None:
        self.letter_s, self.silence_s, self.lines = letter_s, silence_s, []

    def create_timed(self, line, voice, speed, **_):
        self.lines.append(line)
        letter = self.letter_s / speed
        t = np.arange(round(len(line) * letter * 24_000)) / 24_000
        silence = np.zeros(round(self.silence_s * 24_000))
        times = [self.silence_s + letter * i for i in range(len(line))]
        timings = [SimpleNamespace(start=at, end=at + letter) for at in times]
        return np.concatenate([silence, 0.2 * np.sin(2 * np.pi * 220 * t), silence]), 24_000, timings


@pytest.fixture
def narrator():
    def make(**model) -> Narrator:
        made = Narrator.__new__(Narrator)
        made._kokoro = Model(**model)
        made._espeak = Espeak(espeakng_loader.get_library_path(), espeakng_loader.get_data_path())
        return made

    return make


def scene(narration: str, font, seconds: float = 20) -> SceneText:
    brief = {
        "job_id": "voice-001", "topic": "Test", "duration_seconds": seconds, "script": "Only for a test.", "audio": {},
        "scenes": [{"template": "wave_pair", "duration_seconds": seconds, "narration": narration}],
    }  # fmt: skip
    return speech.texts(ProductionBrief.model_validate(brief), font)[0]


SHORT = ["Why?", "How?", "Yes.", "No.", "Gone.", "Now.", "Half.", "One.", "A.", "Go."]
VOLTS = ", ".join(f"{n},{n + 11}7 V" for n in range(12, 32))


@pytest.mark.parametrize("text", SHORT)
def test_one_short_word_is_no_stumble(text, narrator, bold):
    """The model takes half a second for it and leaves more silence than sound."""
    speed, clips = narrator(letter_s=0.14, silence_s=0.8).scene(scene(text, bold))
    assert speed == 1
    assert len(clips) == 1


@pytest.mark.parametrize("letter_s", [0.3, 0.02])
def test_a_stumble_is_noticed(letter_s, narrator, bold):
    with pytest.raises(Faulty, match="sounds per second"):
        narrator(letter_s=letter_s).scene(scene("This sentence is long enough to judge the speed.", bold))


def test_a_sentence_with_many_numbers_takes_several_breaths(narrator, bold):
    text = scene(f"Is it much? We measured {VOLTS}. That is all.", bold, 80)
    made, heard = narrator(), []
    _, clips = made.scene(text, lambda: heard.append(1))
    assert len(made._kokoro.lines) >= 4
    assert max(map(len, made._kokoro.lines)) <= 380
    assert len(heard) == len(made._kokoro.lines)  # a sign of life after each of them
    assert len(clips) == 3
    for (sound, marks), sentence in zip(clips, text.sentences, strict=True):
        assert len(marks) == len(sentence.captions)
        assert marks == sorted(marks)
        assert marks[0] == 0
        assert marks[-1] < len(sound) / RATE
    assert len(set(clips[1][1])) == len(clips[1][1])  # every caption has its own moment


@pytest.mark.parametrize("line", ["a" * 1000, "ab, " * 300, "abc " * 300, "a" * 380, ""])
def test_parts_lose_nothing(line):
    found = parts(line)
    assert all(len(part) <= 380 for _, part in found)
    assert all(line[begin:].startswith(part) for begin, part in found)
    assert "".join(part for _, part in found).replace(" ", "") == line.replace(" ", "")


@pytest.mark.skipif(not VOICE_DIR, reason="VOICE_DIR does not name the files of the voice")
def test_the_real_voice(bold):
    narrator = Narrator(Path(VOICE_DIR), 4)
    for text in (*SHORT, f"We measured {VOLTS}."):
        _, clips = narrator.scene(scene(text, bold, 80))
        assert len(clips) == 1
        assert len(clips[0][0]) > 0.15 * RATE
